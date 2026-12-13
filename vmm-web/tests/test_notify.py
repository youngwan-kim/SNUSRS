"""Notifications, against a local HTTP server and a fake SMTP server. Nothing leaves this computer."""
import json
import socketserver
import stat
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from conftest import wait_until
from fastapi.testclient import TestClient


@pytest.fixture
def hook():
    """Local server that keeps the JSON bodies posted to it: [(path, body)]."""
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, body))
            self.send_response(500 if self.path == "/broken" else 200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    class Server(HTTPServer):
        def server_bind(self):          # without the name lookup of HTTPServer, slow on some systems
            socketserver.TCPServer.server_bind(self)
            self.server_name, self.server_port = "127.0.0.1", self.server_address[1]

    server = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.received = received
    server.url = f"http://127.0.0.1:{server.server_port}"
    yield server
    server.shutdown()


@pytest.fixture
def fast(monkeypatch):
    import core.notify
    monkeypatch.setattr(core.notify, "COLLECT_S", 0.3)
    monkeypatch.setattr(core.notify, "MIN_INTERVAL_S", 1.0)


class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout):
        self.host, self.port = host, port
        self.logged_in = None

    def __enter__(self): return self
    def __exit__(self, *args): pass
    def ehlo(self): pass
    def has_extn(self, name): return False
    def login(self, user, password): self.logged_in = (user, password)

    def send_message(self, message):
        FakeSMTP.sent.append((self.host, self.port, self.logged_in, message))


def settings(client, **values):
    current = client.get("/api/notify").json()
    r = client.put("/api/notify", json={**current, **values})
    assert r.status_code == 200, r.text
    return r.json()


def test_errors_are_sent_together(client, hook, fast):
    from core.events import events
    settings(client, webhook_url=hook.url + "/hook", name="GEM test stand")
    assert client.get("/api/state").json()["notify"]["channels"] == ["webhook"]
    events.info("Run 1 completed")              # not wanted by default
    events.warning("Alarm: something mild")     # neither
    events.error("Alarm: VMM 2.0.1 at 75.1 °C")
    events.error("Run 1: Recording failed")
    wait_until(lambda: hook.received, 5)
    (path, body), = hook.received
    lines = body["text"].splitlines()
    assert path == "/hook" and lines[0] == "GEM test stand" and len(lines) == 3
    assert lines[1].endswith("ERROR: Alarm: VMM 2.0.1 at 75.1 °C") and lines[2].endswith("ERROR: Run 1: Recording failed")
    wait_until(lambda: client.get("/api/state").json()["notify"]["last"], 5)
    assert client.get("/api/state").json()["notify"]["last"]["ok"]


def test_warnings_and_run_ends_when_wanted(client, hook, fast):
    from core.events import events
    settings(client, webhook_url=hook.url + "/hook", warnings=True, run_end=True)
    events.warning("Alarm: FEC 2 lost 7 frames in 30 s")
    events.info("Run 4 completed")
    events.info("Configuration loaded")         # never
    wait_until(lambda: hook.received, 5)
    text = hook.received[0][1]["text"]
    assert "WARNING: Alarm: FEC 2 lost 7 frames" in text and "INFO: Run 4 completed" in text
    assert "Configuration loaded" not in text


def test_failure_is_reported_once_and_not_resent(client, hook, fast):
    from core.events import events
    settings(client, webhook_url=hook.url + "/broken", warnings=True)
    events.error("Run 2: something")
    wait_until(lambda: (client.get("/api/state").json()["notify"]["last"] or {}).get("ok") is False, 5)
    log = [e for e in client.get("/api/log").json() if e["message"].startswith("Notification not sent")]
    assert len(log) == 1 and "webhook: HTTP Error 500" in log[0]["message"]
    import time
    time.sleep(1.5)
    assert len(hook.received) == 1           # the warning about the failure is not sent again


def test_telegram_discord_and_email(client, hook, fast, monkeypatch):
    import core.notify
    monkeypatch.setattr(core.notify, "TELEGRAM_API", hook.url)
    monkeypatch.setattr(core.notify.smtplib, "SMTP", FakeSMTP)
    FakeSMTP.sent.clear()
    settings(client, webhook_url=hook.url + "/discord/api/webhooks/1", telegram_token="123:abc", telegram_chat="-42",
             email_to="shift@example.org", smtp_host="smtp.example.org", smtp_user="daq", smtp_password="pw")
    assert client.post("/api/notify/test").json() == {"webhook": None, "Telegram": None, "email": None}
    bodies = dict(hook.received)
    assert bodies["/discord/api/webhooks/1"]["content"].endswith("Test message. Notifications work.")
    assert bodies["/bot123:abc/sendMessage"]["chat_id"] == "-42"
    (host, port, login, message), = FakeSMTP.sent
    assert (host, port, login, message["To"]) == ("smtp.example.org", 587, ("daq", "pw"), "shift@example.org")
    assert message["Subject"] == "SNUSRS DAQ: test message"


def test_secrets_are_masked_kept_and_private(client, app, hook, tmp_path):
    shown = settings(client, webhook_url=hook.url + "/hook", telegram_token="123:abc", telegram_chat="7")
    assert shown["webhook_url"] == shown["telegram_token"] == "********" and shown["smtp_password"] == ""
    settings(client, name="renamed")            # the masks keep the secrets
    from core.notify import notifier
    assert notifier.settings.telegram_token == "123:abc" and notifier.settings.webhook_url.endswith("/hook")
    settings(client, telegram_token="")         # empty removes
    assert notifier.settings.channels() == ["webhook"]
    path = tmp_path / "notify.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "123:abc" not in json.dumps(client.get("/api/state").json())
    assert client.put("/api/notify", json={"webhook_url": "ftp://x"}).status_code == 422
    with TestClient(app, client=("10.1.2.3", 50000)) as viewer:
        assert viewer.get("/api/notify").status_code == 403
        assert viewer.post("/api/notify/test").status_code == 403


def test_test_without_channels(client):
    assert client.post("/api/notify/test").status_code == 409
