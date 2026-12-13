"""In-memory event log shared by all clients; also forwarded to Python logging."""
import itertools
import logging
import threading
import time
from collections import deque

log = logging.getLogger("daq")
_LEVELS = {"info": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}


class EventLog:
    def __init__(self, size: int = 2000):
        self._entries: deque[dict] = deque(maxlen=size)
        self._ids = itertools.count(1)
        self._lock = threading.Lock()

    def add(self, level: str, message: str) -> dict:
        with self._lock:
            entry = {"id": next(self._ids), "time": time.time(), "level": level, "message": message}
            self._entries.append(entry)
        log.log(_LEVELS[level], message)
        return entry

    def info(self, message: str): self.add("info", message)
    def warning(self, message: str): self.add("warning", message)
    def error(self, message: str): self.add("error", message)

    def since(self, last_id: int = 0) -> list[dict]:
        with self._lock:
            return [e for e in self._entries if e["id"] > last_id]


events = EventLog()
