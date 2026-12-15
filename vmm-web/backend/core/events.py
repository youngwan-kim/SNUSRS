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
        self._file = None
        self.listeners: list = []       # called with every new entry, from the thread that adds it

    def add(self, level: str, message: str) -> dict:
        with self._lock:
            entry = {"id": next(self._ids), "time": time.time(), "level": level, "message": message}
            self._entries.append(entry)
            if self._file:
                stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(entry["time"]))
                self._file.write(f"{stamp}  {level.upper():<7}  {message}\n")
        log.log(_LEVELS[level], message)
        for listener in list(self.listeners):
            try:
                listener(entry)
            except Exception:
                log.exception("Event listener failed")
        return entry

    def copy_to(self, path=None):
        """Also write new entries to this file (the log of a run), until called with None."""
        new = open(path, "a", buffering=1) if path else None
        with self._lock:
            old, self._file = self._file, new
        if old:
            old.close()

    def info(self, message: str): self.add("info", message)
    def warning(self, message: str): self.add("warning", message)
    def error(self, message: str): self.add("error", message)

    def since(self, last_id: int = 0) -> list[dict]:
        with self._lock:
            return [e for e in self._entries if e["id"] > last_id]


events = EventLog()
