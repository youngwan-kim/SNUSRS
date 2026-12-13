"""
Sends errors, and if wanted warnings and run ends, from the event log to a chat or by email:

    webhook    Slack, Mattermost, Rocket.Chat, Teams workflows: {"text": …}; Discord: {"content": …}
    Telegram   bot token and chat ID
    email      SMTP

Messages are collected for a few seconds and sent together, at most one every MIN_INTERVAL_S, so a
burst of errors gives one message. The settings, with passwords and tokens, are kept next to the
control password (outside the repository); viewers never see them, and the controller sees the
secrets only as SECRET_MASK.
"""
import json
import logging
import os
import queue
import re
import smtplib
import ssl
import threading
import time
import urllib.request
from email.message import EmailMessage

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.events import events
from core.settings import settings

log = logging.getLogger(__name__)

COLLECT_S = 5.0
MIN_INTERVAL_S = 30.0
MAX_LINES = 20
TIMEOUT_S = 10
TELEGRAM_API = "https://api.telegram.org"
SECRETS = ("webhook_url", "telegram_token", "smtp_password")
SECRET_MASK = "********"
_RUN_END = re.compile(r"Run \d+ (completed|stopped)")
_OWN = "Notification"           # own messages are never sent, or a failure would repeat itself


class NotifySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field("SNUSRS DAQ", max_length=60)          # first line of every message
    errors: bool = True             # run errors, error alarms, everything logged as error
    warnings: bool = False
    run_end: bool = False           # also when a run completes or is stopped
    webhook_url: str = ""
    telegram_token: str = ""
    telegram_chat: str = ""
    email_to: str = ""              # comma-separated
    email_from: str = ""
    smtp_host: str = ""
    smtp_port: int = Field(587, ge=1, le=65535)
    smtp_user: str = ""
    smtp_password: str = ""

    @field_validator("webhook_url")
    @classmethod
    def _url(cls, value: str) -> str:
        if value and value != SECRET_MASK and not re.match(r"https?://", value):
            raise ValueError("The webhook address must start with https:// or http://")
        return value

    def channels(self) -> list[str]:
        found = []
        if self.webhook_url:
            found.append("webhook")
        if self.telegram_token and self.telegram_chat:
            found.append("Telegram")
        if self.email_to and self.smtp_host:
            found.append("email")
        return found


class Notifier:
    def __init__(self):
        self.settings = NotifySettings()
        self.last: dict | None = None           # {"time", "ok", "message"}
        self._queue: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._last_sent = 0.0

    @property
    def _file(self):
        return settings.password_file.parent / "notify.json"

    # ── settings ─────────────────────────────────────────────────────────────

    def load(self):
        try:
            self.settings = NotifySettings(**json.loads(self._file.read_text()))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            events.warning(f"{_OWN} settings not read: {exc}")

    def masked(self) -> dict:
        """The settings for the controller's dialog, without the secrets."""
        data = self.settings.model_dump()
        for key in SECRETS:
            if data[key]:
                data[key] = SECRET_MASK
        return data

    def set(self, new: NotifySettings):
        """SECRET_MASK keeps a secret as it is; an empty field removes it."""
        data = new.model_dump()
        for key in SECRETS:
            if data[key] == SECRET_MASK:
                data[key] = getattr(self.settings, key)
        self.settings = NotifySettings(**data)
        self._file.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self._file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        channels = self.settings.channels()
        events.info(f"{_OWN}s: " + (", ".join(channels) if channels else "none"))

    def public(self) -> dict:
        s = self.settings
        return {"channels": s.channels(), "errors": s.errors, "warnings": s.warnings,
                "run_end": s.run_end, "last": self.last}

    # ── sending ──────────────────────────────────────────────────────────────

    def start(self):
        self.load()
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._work, daemon=True, name="notify")
        self._thread.start()
        if self._on_event not in events.listeners:
            events.listeners.append(self._on_event)

    def stop(self):
        if self._on_event in events.listeners:
            events.listeners.remove(self._on_event)
        if self._thread:
            self._queue.put(None)
            self._thread.join(timeout=TIMEOUT_S + 2)
            self._thread = None

    def _on_event(self, entry: dict):
        """Called by the event log for every entry, from any thread. Must be quick."""
        s, message = self.settings, entry["message"]
        if message.startswith(_OWN) or not s.channels():
            return
        level = entry["level"]
        if (level == "error" and s.errors) or (level == "warning" and s.warnings) \
                or (s.run_end and _RUN_END.match(message)):
            self._queue.put(entry)

    def _work(self):
        while True:
            entry = self._queue.get()
            if entry is None:
                return
            batch, end = [entry], time.monotonic() + COLLECT_S
            end = max(end, self._last_sent + MIN_INTERVAL_S)
            while (remaining := end - time.monotonic()) > 0:
                try:
                    more = self._queue.get(timeout=remaining)
                except queue.Empty:
                    break
                if more is None:
                    self._send_batch(batch)
                    return
                batch.append(more)
            self._send_batch(batch)

    def _send_batch(self, batch: list[dict]):
        lines = [f"{time.strftime('%H:%M:%S', time.localtime(e['time']))} {e['level'].upper()}: {e['message']}"
                 for e in batch[:MAX_LINES]]
        if len(batch) > MAX_LINES:
            lines.append(f"… and {len(batch) - MAX_LINES} more, see the log")
        self._last_sent = time.monotonic()
        results = self.send("\n".join(lines))
        failed = {k: v for k, v in results.items() if v}
        self.last = {"time": time.time(), "ok": not failed,
                     "message": "; ".join(f"{k}: {v}" for k, v in failed.items()) or None}
        if failed:
            events.warning(f"{_OWN} not sent: {self.last['message']}")

    def send(self, text: str, subject: str | None = None) -> dict[str, str | None]:
        """Send to every channel. Returns channel → None, or the error. Blocking."""
        s = self.settings
        text = f"{s.name}\n{text}"
        subject = subject or f"{s.name}: " + text.splitlines()[1][:80]
        results = {}
        for channel, send in (("webhook", self._webhook), ("Telegram", self._telegram), ("email", self._email)):
            if channel not in s.channels():
                continue
            try:
                send(text, subject)
                results[channel] = None
            except Exception as exc:        # network, HTTP, SMTP: reported, never raised
                log.warning("%s notification failed: %s", channel, exc)
                results[channel] = str(exc) or type(exc).__name__
        return results

    def _webhook(self, text: str, subject: str):
        url = self.settings.webhook_url
        body = {"content": text} if "discord" in url else {"text": text}
        _post_json(url, body)

    def _telegram(self, text: str, subject: str):
        s = self.settings
        _post_json(f"{TELEGRAM_API}/bot{s.telegram_token}/sendMessage", {"chat_id": s.telegram_chat, "text": text})

    def _email(self, text: str, subject: str):
        s = self.settings
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = s.email_from or s.smtp_user or "snusrs-daq"
        message["To"] = s.email_to
        message.set_content(text)
        if s.smtp_port == 465:
            server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=TIMEOUT_S,
                                      context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=TIMEOUT_S)
        with server:
            server.ehlo()
            if s.smtp_port != 465 and server.has_extn("starttls"):
                server.starttls(context=ssl.create_default_context())
            if s.smtp_user:
                server.login(s.smtp_user, s.smtp_password)
            server.send_message(message)


def _post_json(url: str, body: dict):
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as reply:
        reply.read()


notifier = Notifier()
