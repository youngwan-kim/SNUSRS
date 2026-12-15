"""
Who may control the DAQ. Everybody can watch; commands need the control token, which one client
holds at a time. The DAQ PC itself needs no password and can always take over. Other computers need
the password set with set_password.py; without one they can only watch.
"""
import asyncio
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import time

from core.events import events
from core.settings import settings

# Browsers slow down timers of hidden tabs to one per minute, so allow for two missed signs of life
TIMEOUT_S = 150
_SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}


class AccessDenied(Exception):
    """Shown to the user with status 403."""


def is_local(host: str | None) -> bool:
    try:
        address = ipaddress.ip_address(host or "")
    except ValueError:
        return False
    return (getattr(address, "ipv4_mapped", None) or address).is_loopback


def set_password(password: str):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    path = settings.password_file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    # readable by the owner only, from the moment it exists
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump({"salt": salt.hex(), "hash": digest.hex()}, f)


def password_is_set() -> bool:
    return settings.password_file.exists()


def check_password(password: str) -> bool:
    stored = json.loads(settings.password_file.read_text())
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(stored["salt"]), **_SCRYPT)
    return hmac.compare_digest(digest.hex(), stored["hash"])


class Access:
    def __init__(self):
        self._token: str | None = None
        self._id: str | None = None         # public identifier of the holder
        self._name = ""
        self._last_seen = 0.0
        self._password_lock = asyncio.Lock()

    def _expire(self):
        if self._token and time.monotonic() - self._last_seen > TIMEOUT_S:
            events.info(f"{self._name} is gone, control is free")
            self._token = self._id = None

    def public(self) -> dict:
        self._expire()
        return {"id": self._id, "holder": self._name if self._token else None}

    async def take(self, name: str, local: bool, password: str = "") -> dict:
        name = " ".join(name.split())[:40] or ("DAQ PC" if local else "unnamed")
        if not local:
            if not password_is_set():
                raise AccessDenied("No password is set on the DAQ PC, so other computers can only watch")
            async with self._password_lock:     # one attempt per second, for everybody together
                if not check_password(password):
                    await asyncio.sleep(1)
                    events.warning(f"Wrong control password from {name}")
                    raise AccessDenied("Wrong password")
        self._expire()
        if self._token:
            if not local:
                raise AccessDenied(f"{self._name} has control. Ask them to release it.")
            events.warning(f"{name} took control from {self._name}")
        else:
            events.info(f"{name} has control")
        self._token, self._id = secrets.token_urlsafe(24), secrets.token_hex(4)
        self._name, self._last_seen = name, time.monotonic()
        return {"token": self._token, "id": self._id}

    def check(self, token: str | None):
        """Raise AccessDenied unless this is the token of the current holder."""
        self._expire()
        if not (self._token and token and hmac.compare_digest(token.encode(), self._token.encode())):
            raise AccessDenied(f"{self._name} has control" if self._token else "Take control first")
        self._last_seen = time.monotonic()

    def release(self, token: str | None):
        self.check(token)
        events.info(f"{self._name} released control")
        self._token = self._id = None


access = Access()
