"""
Housekeeping and alarms, after the monitoring panel of the BabyMIND client.

At a fixed interval (during runs, always, or never) the server checks the links and reads the VMM
temperatures. While acquisition is on it also watches the data of every FEC each second: frames that
stop arriving, and frames lost on the way.

Alarms latch: one stays until somebody acknowledges it, also when its cause has gone, so that a
problem during the night is still seen in the morning. While an error alarm is not acknowledged no
run can be started, and a run in progress can be stopped by it.
"""
import asyncio
import csv
import json
import logging
import time
from collections import deque
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from acquisition.monitor import get_monitor
from core.events import events
from core.settings import settings
from core.state import TEMPERATURE, DaqError, daq
from run.controller import run

log = logging.getLogger(__name__)

TICK_S = 1.0
RETRY_S = 5.0               # after a cycle skipped because another operation was running
HISTORY = 2880              # temperature readings kept per VMM: one day at 30 s


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["run", "always", "off"] = "run"       # when to read the hardware
    interval_s: float = Field(30, ge=5, le=3600)
    temp_warning_c: float = Field(60, ge=0, le=150)
    temp_error_c: float = Field(70, ge=0, le=150)
    no_data_s: float = Field(30, ge=0, le=3600)         # 0: off
    lost_frames: int = Field(0, ge=0)                   # warn above this many per interval
    stop_run: bool = False                              # an error alarm stops the run

    @model_validator(mode="after")
    def _order(self):
        if self.temp_error_c < self.temp_warning_c:
            raise ValueError("The error temperature must not be below the warning temperature")
        return self


class Housekeeping:
    def __init__(self):
        self.limits = Limits()
        self.alarms: dict[str, dict] = {}       # by cause, e.g. "temp:2.0.1"
        self.history: dict[str, deque] = {}     # "fec.hybrid.vmm" → (time, °C)
        self.last_read: float | None = None
        self._next_id = 1
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._due = 0.0                         # monotonic time of the next hardware read
        self._data: dict[str, dict] = {}        # FEC number → frames seen, for the data checks
        self._window_start = 0.0
        self._was_running = False
        self._forced = False                    # read once, whatever the mode

    # ── settings ─────────────────────────────────────────────────────────────

    @property
    def _file(self):
        return settings.data_dir / "housekeeping.json"

    def load(self):
        try:
            self.limits = Limits(**json.loads(self._file.read_text()))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            events.warning(f"Alarm limits not read, using the defaults: {exc}")

    def set_limits(self, limits: Limits):
        self.limits = limits
        self._file.parent.mkdir(parents=True, exist_ok=True)
        self._file.write_text(json.dumps(limits.model_dump(), indent=2))
        events.info("Alarm limits changed: " + ", ".join(f"{k}={v}" for k, v in limits.model_dump().items()))
        self._due = 0.0
        self._wake.set()

    # ── state ────────────────────────────────────────────────────────────────

    def public(self) -> dict:
        return {"limits": self.limits.model_dump(), "last_read": self.last_read,
                "alarms": sorted(self.alarms.values(), key=lambda a: a["id"]),
                "blocking": self.blocking(), "data": self.fec_data()}

    @staticmethod
    def fec_data() -> dict[str, dict]:
        """FEC number → frames, lost frames and hits received from it since the histogram reset."""
        if daq.config is None:
            return {}
        senders = get_monitor().per_sender()
        empty = {"frames": 0, "lost_frames": 0, "hits": 0}
        return {str(f["fec"]): senders.get(f["ip_fec"], empty) for f in daq.config["fecs"]}

    def history_points(self) -> dict:
        return {key: list(points) for key, points in self.history.items()}

    def blocking(self) -> bool:
        return any(a["level"] == "error" and not a["acknowledged"] for a in self.alarms.values())

    def require_acknowledged(self):
        if self.blocking():
            raise DaqError("Acknowledge the alarms first")

    def acknowledge(self):
        if not self.alarms:
            return
        events.info("Alarms acknowledged")
        for key, alarm in list(self.alarms.items()):
            if alarm["active"]:
                alarm["acknowledged"] = True
            else:
                del self.alarms[key]

    # ── alarms ───────────────────────────────────────────────────────────────

    def _raise(self, key: str, level: str, text: str):
        alarm = self.alarms.get(key)
        now = time.time()
        if alarm and alarm["active"] and alarm["level"] == level:
            alarm.update(text=text, last=now)
            return
        if alarm and alarm["active"] and alarm["level"] == "error":
            alarm.update(last=now)          # an error does not become a warning before it clears
            return
        self.alarms[key] = {"id": self._next_id, "level": level, "text": text, "first": now,
                            "last": now, "active": True, "acknowledged": False}
        self._next_id += 1
        (events.error if level == "error" else events.warning)(f"Alarm: {text}")
        if level == "error" and self.limits.stop_run and run.active:
            run.stop(f"Stopped by an alarm: {text}")

    def _clear(self, key: str):
        alarm = self.alarms.get(key)
        if not alarm or not alarm["active"]:
            return
        events.info(f"Back to normal: {alarm['text']}")
        if alarm["acknowledged"]:
            del self.alarms[key]
        else:
            alarm["active"] = False

    def _clear_prefix(self, prefix: str, keep: set[str] = frozenset()):
        for key in [k for k in self.alarms if k.startswith(prefix) and k not in keep]:
            self._clear(key)

    # ── loop ─────────────────────────────────────────────────────────────────

    def start(self):
        self.load()
        self._wake = asyncio.Event()        # of the running event loop
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def read_now(self):
        """Read the hardware at the next tick, whatever the mode."""
        if daq.config is None:
            raise DaqError("Load a configuration first")
        self._due, self._forced = 0.0, True
        self._wake.set()

    async def _loop(self):
        while True:
            try:
                await asyncio.wait_for(self._wake.wait(), TICK_S)
            except TimeoutError:
                pass
            self._wake.clear()
            try:
                self._check_data()
                if self._reading_due():
                    await self._read_hardware()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Housekeeping failed")
                self._due = time.monotonic() + self.limits.interval_s

    def _reading_due(self) -> bool:
        if daq.config is None or time.monotonic() < self._due:
            return False
        mode = self.limits.mode
        return self._forced or mode == "always" or (mode == "run" and run.active)

    async def _read_hardware(self):
        try:
            async with daq.operation("housekeeping", while_running=True):
                self._forced = False
                self._due = time.monotonic() + self.limits.interval_s
                await self._links()
                await self._temperatures()
        except DaqError:            # something else is using the hardware: try again soon
            self._due = time.monotonic() + RETRY_S

    async def _links(self):
        await daq.link_status(quiet=True)
        for number, fec in daq.fecs.items():
            if not fec["reachable"]:
                self._raise(f"fec:{number}", "error", f"FEC {number} does not answer")
                continue
            self._clear(f"fec:{number}")
            for h, state in fec["hybrids"].items():
                key = f"link:{number}.{h}"
                if state == "error":
                    self._raise(key, "error", f"FEC {number} hybrid {h}: link lost "
                                              f"(state {fec['links'][int(h)]})")
                else:
                    self._clear(key)

    async def _temperatures(self):
        """Only VMMs whose monitoring output shows the temperature, and only when configured."""
        if daq.config is None or daq.configured_revision != daq.revision:
            return
        silent = {n for n, f in daq.fecs.items() if not f["reachable"]}
        result = await daq.read_adc(skip=silent)
        self.last_read = daq.readings["time"]
        limits, rows = self.limits, []
        for key, reading in result["readings"].items():
            fec, hybrid, vmm = key.split(".")
            name = f"FEC {fec} hybrid {hybrid} VMM {vmm}"
            if reading["raw_mv"] is None:
                self._raise(f"read:{key}", "warning", f"{name}: no reply from the ADC")
                continue
            self._clear(f"read:{key}")
            temp = reading["temp_c"]
            if temp is None:
                continue
            self.history.setdefault(key, deque(maxlen=HISTORY)).append((self.last_read, temp))
            rows.append((self.last_read, key, temp, reading["raw_mv"]))
            if temp >= limits.temp_error_c:
                self._raise(f"temp:{key}", "error", f"{name} at {temp:.1f} °C "
                                                    f"(limit {limits.temp_error_c:g} °C)")
            elif temp >= limits.temp_warning_c:
                self._raise(f"temp:{key}", "warning", f"{name} at {temp:.1f} °C "
                                                      f"(warning at {limits.temp_warning_c:g} °C)")
            else:
                self._clear(f"temp:{key}")
        self._write_run_file(rows)

    def _write_run_file(self, rows: list):
        folder = run.folder
        if folder is None or not rows:
            return
        path = folder / "housekeeping.csv"
        new = not path.exists()
        try:
            with path.open("a", newline="") as f:
                writer = csv.writer(f)
                if new:
                    writer.writerow(["time", "vmm", "temperature_c", "monitor_mv"])
                writer.writerows((f"{t:.1f}", k, temp, mv) for t, k, temp, mv in rows)
        except OSError as exc:
            log.warning("Cannot write %s: %s", path, exc)

    # ── data checks, every tick while acquisition is on ──────────────────────

    def _check_data(self):
        running = daq.acq_running and daq.config is not None
        if not running:
            if self._was_running:
                self._clear_prefix("data:")
                self._clear_prefix("lost:")
            self._was_running = False
            return
        now = time.monotonic()
        counts = self.fec_data()
        if not self._was_running:       # acquisition just started
            self._was_running = True
            self._window_start = now
            self._data = {n: {"frames": c["frames"], "since": now, "lost": c["lost_frames"]}
                          for n, c in counts.items()}
            return
        limits = self.limits
        for number, count in counts.items():
            seen = self._data.setdefault(number, {"frames": 0, "since": now, "lost": 0})
            if count["frames"] != seen["frames"]:
                seen.update(frames=count["frames"], since=now)
                self._clear(f"data:{number}")
            elif limits.no_data_s and now - seen["since"] >= limits.no_data_s:
                self._raise(f"data:{number}", "error",
                            f"No data from FEC {number} for {now - seen['since']:.0f} s")
        if now - self._window_start >= limits.interval_s:
            self._window_start = now
            for number, count in counts.items():
                seen = self._data[number]
                new, seen["lost"] = count["lost_frames"] - seen["lost"], count["lost_frames"]
                if new > limits.lost_frames:
                    self._raise(f"lost:{number}", "warning",
                                f"FEC {number} lost {new} frames in {limits.interval_s:g} s")
                else:
                    self._clear(f"lost:{number}")


housekeeping = Housekeeping()
