"""
Raw log of every command sent to a FEC and every reply, for debugging the hardware.

The last entries are kept in memory for the interface; all of them go to one file per day:

    <data folder>/commands/commands_20261213.log
"""
import itertools
import logging
import threading
import time
from collections import deque

from core.settings import settings

log = logging.getLogger(__name__)

PORT_NAMES = {6600: "VMMAPP", 6602: "S6", 6603: "VMMASIC", 6604: "I2C", 6007: "FEC"}


def _hex(data: bytes) -> str:
    """Hex in groups of 4 bytes, as the SRS words."""
    text = data.hex()
    return " ".join(text[i:i + 8] for i in range(0, len(text), 8))


class CommandLog:
    def __init__(self, size: int = 1000):
        self._entries: deque[dict] = deque(maxlen=size)
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._file = None
        self._file_day: str | None = None
        self._failed = False

    def record(self, direction: str, ip: str, port: int, data: bytes | None = None, note: str = ""):
        """
        direction: "send", "reply", "timeout" or "error". port: the FEC port without the offset.
        Called from worker threads.
        """
        if not settings.command_log:
            return
        entry = {"id": 0, "time": time.time(), "dir": direction, "ip": ip,
                 "port": PORT_NAMES.get(port, str(port)), "size": len(data) if data else 0,
                 "hex": _hex(data) if data else "", "note": note}
        with self._lock:
            entry["id"] = next(self._ids)
            self._entries.append(entry)
            self._write(entry)

    def _write(self, entry: dict):
        day = time.strftime("%Y%m%d", time.localtime(entry["time"]))
        try:
            folder = settings.data_dir / "commands"
            path = folder / f"commands_{day}.log"
            if self._file is None or self._file_day != day or self._file.name != str(path):
                if self._file:
                    self._file.close()
                folder.mkdir(parents=True, exist_ok=True)
                self._file, self._file_day = open(path, "a", buffering=1), day
            self._file.write(self.format(entry) + "\n")
            self._failed = False
        except OSError as exc:
            if not self._failed:        # once, not for every command
                log.error("Cannot write the command log: %s", exc)
            self._failed = True
            self._file = None

    @staticmethod
    def format(entry: dict) -> str:
        t = entry["time"]
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)) + f".{int(t % 1 * 1000):03d}"
        arrow = {"send": "->", "reply": "<-"}.get(entry["dir"], "!!")
        text = entry["hex"] or entry["note"]
        if entry["hex"] and entry["note"]:
            text += f"  ({entry['note']})"
        return (f"{stamp}  {arrow} {entry['ip']:>15}  {entry['port']:<7} {entry['size']:>5} B  {text}")

    def since(self, last_id: int = 0) -> list[dict]:
        with self._lock:
            return [e for e in self._entries if e["id"] > last_id]

    def close(self):
        with self._lock:
            if self._file:
                self._file.close()
            self._file = None


command_log = CommandLog()
