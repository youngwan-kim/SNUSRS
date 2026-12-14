"""
The automatic run sequence, after InitRunThread of the BabyMIND client:

    configure → for each subrun: start recorder → ACQ on → take data → ACQ off → close file

Stop and every error go through the same way out: ACQ off, then close the file. After an error the
controls stay locked until somebody acknowledges the message.
"""
import asyncio
import json
import logging
import re
import shutil
import time
from pathlib import Path

from acquisition import archive
from acquisition.monitor import get_monitor
from core.events import events
from core.settings import settings
from core.state import DaqError, daq
from run import store
from run.processing import processor
from run.recorder import RecorderError, RecorderFactory

log = logging.getLogger(__name__)

TICK_S = 0.25
PAUSE_S = 2.0                   # between subruns
ACQ_OFF_ATTEMPTS = 3
MIN_FREE_BYTES = 1_000_000_000
MAX_SUBRUNS = 1000              # as in BabyMIND
TIME_LEFT_WARNING_S = 3600      # warn once per run when the disk will be full within this time

DEFAULT_SETTINGS = {"run_type": "test", "subrun_length_s": 390, "n_subruns": 1, "comment": ""}


def disk_free(path: Path) -> int | None:
    """Free bytes on the disk of path, or of its nearest existing parent."""
    for folder in (path, *path.parents):
        try:
            return shutil.disk_usage(folder).free
        except OSError:
            continue
    return None


class RunError(Exception):
    """Ends the run. The message is shown to the operator."""


class RunController:
    def __init__(self):
        self.state = "idle"     # idle, configuring, starting, taking data, stopping, pause
        self.message: str | None = None     # error waiting to be acknowledged
        self.settings = dict(DEFAULT_SETTINGS)
        self._info: dict | None = None      # content of run.json, of the current or last run
        self._dir: Path | None = None
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._stop_reason: str | None = None    # shown as an error when the run has ended
        self._subrun_start: float | None = None     # monotonic time of ACQ on
        self._recorder = None
        self._write_rate = 0.0
        self._disk_free: int | None = None
        self._time_left_warned = False
        self._next_number = 1

    # ── state ────────────────────────────────────────────────────────────────

    @property
    def active(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def folder(self) -> Path | None:
        """Folder of the run in progress."""
        return self._dir if self.active else None

    def require_idle(self, allow_locked: bool = False):
        """For commands that must not interfere with a run."""
        if self.active:
            raise DaqError("A run is in progress. Use Stop Run first.")
        if self.message and not allow_locked:
            raise DaqError("Acknowledge the error message first")

    def public(self) -> dict:
        info = self._info or {}
        elapsed = time.monotonic() - self._subrun_start if self._subrun_start else None
        return {
            "state": self.state,
            "active": self.active,
            "stopping": self.active and self._stop.is_set(),
            "message": self.message,
            "settings": self.settings,
            "next_run": self._next_number,
            "run": info.get("run"),
            "run_type": info.get("run_type"),
            "status": info.get("status"),
            "subrun": len(info.get("subruns", [])),     # completed ones = number of the current one
            "n_subruns": info.get("n_subruns"),
            "subrun_length_s": info.get("subrun_length_s"),
            "elapsed_s": round(elapsed, 1) if elapsed is not None else None,
            "file_bytes": self._recorder.size if self._recorder else None,
            "write_rate": round(self._write_rate),
            "disk_free": self._disk_free if self.active else disk_free(settings.data_dir),
            "time_left_s": self.time_left(),
            "recorder": self._recorder.name if self._recorder else None,
        }

    def time_left(self) -> float | None:
        """Seconds until the disk is full (down to the minimum kept free) at the present write rate."""
        if not self.active or self._recorder is None or self._write_rate <= 0 or self._disk_free is None:
            return None
        return max(self._disk_free - MIN_FREE_BYTES, 0) / self._write_rate

    def recover(self):
        """At server start: continue the numbering and deal with a run that was cut off."""
        self._next_number = store.next_run_number()
        dirs = store.run_dirs()
        infos = {n: info for n, path in dirs.items() if (info := store.read_info(path))}
        if infos:
            last = infos[max(infos)]
            self.settings.update({k: last[k] for k in DEFAULT_SETTINGS if k in last})
        for number, info in infos.items():
            if info.get("status") != "running":
                continue
            message = f"Run {number} was interrupted because the server stopped"
            info.update(status="interrupted", message=message, end=time.time())
            store.write_json(dirs[number] / "run.json", info)
            events.error(message)
            self._info, self.message = info, message
            try:
                config = json.loads((dirs[number] / "config.json").read_text())
                daq.set_config(config, info.get("config_name"))
            except (OSError, ValueError, DaqError) as exc:
                events.warning(f"Cannot load the configuration of run {number}: {exc}")
                continue
            # Nobody switched ACQ off, so regard it as on until a FEC confirms the opposite
            daq.acq_running = True
            self.message += ". The FECs may still be sending data: press Stop ACQ."

    # ── commands ─────────────────────────────────────────────────────────────

    def start(self, run_type: str, subrun_length_s: int, n_subruns: int, comment: str = "",
              run: int | None = None) -> dict:
        self.require_idle()
        if daq.config is None:
            raise DaqError("Load a configuration first")
        if daq.acq_running:
            raise DaqError("Stop acquisition first")
        if daq.busy:
            raise DaqError(f"Please wait: {daq.busy} in progress")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", run_type):
            raise DaqError("The run type may only contain letters, digits, - and _ (up to 32)")
        if not 0 <= subrun_length_s <= 7 * 86400:
            raise DaqError("The subrun length must be between 0 (until stopped) and 7 days")
        if not 1 <= n_subruns <= MAX_SUBRUNS:
            raise DaqError(f"The number of subruns must be between 1 and {MAX_SUBRUNS}")
        if subrun_length_s == 0 and n_subruns > 1:
            raise DaqError("A subrun without time limit must be the only one")
        number = store.next_run_number() if run is None else run
        if not 1 <= number <= 999999:
            raise DaqError("The run number must be between 1 and 999999")
        try:
            self._dir = store.create_run(number, run_type)
            self._check_disk()
            store.write_json(self._dir / "config.json", daq.config)
            self.settings = {"run_type": run_type, "subrun_length_s": subrun_length_s,
                             "n_subruns": n_subruns, "comment": comment}
            self._info = {"run": number, **self.settings, "status": "running", "message": None,
                          "config_name": daq.config_name, "start": time.time(), "end": None,
                          "hardware": daq.hardware(), "subruns": []}
            self._save()
            events.copy_to(self._dir / "run.log")
        except FileExistsError as exc:
            raise DaqError(f"{exc}. Choose another number.") from None
        except (OSError, RunError) as exc:
            raise DaqError(f"Cannot prepare the run folder: {exc}") from None
        self._next_number = store.next_run_number()
        self._stop.clear()
        self._stop_reason = None
        self._time_left_warned = False
        self._task = asyncio.create_task(self._run())
        return {"run": number}

    def stop(self, reason: str | None = None):
        """reason: why the run is stopped other than by the operator; locks the controls."""
        if not self.active:
            raise DaqError("No run is in progress")
        if reason and not self._stop_reason:
            self._stop_reason = reason
        if not self._stop.is_set():
            events.info(reason or "Stop Run requested")
            self._stop.set()

    def acknowledge(self):
        if self.message:
            events.info("Message acknowledged")
            self.message = None

    async def shutdown(self):
        """End a run properly before the server exits."""
        if self.active:
            events.warning("Server is stopping: ending the run")
            self._stop.set()
            await self._task

    # ── sequence ─────────────────────────────────────────────────────────────

    async def _run(self):
        info = self._info
        status, message = "completed", None
        try:
            events.info(f"Run {info['run']} ({info['run_type']}) started: {info['n_subruns']} subrun(s), "
                        + (f"{info['subrun_length_s']} s each" if info["subrun_length_s"]
                           else "until stopped"))
            self.state = "configuring"
            if not (await daq.configure(wait=True))["ok"]:
                raise RunError("The configuration failed. See the log.")
            get_monitor().hist.reset()
            recorders = RecorderFactory(daq.config)
            for subrun in range(info["n_subruns"]):
                if subrun:
                    self.state = "pause"
                    await self._sleep(PAUSE_S)
                if self._stop.is_set():
                    break
                await self._take_subrun(subrun, recorders)
            if self._stop.is_set():
                status, message = "stopped", self._stop_reason
        except (RunError, RecorderError, DaqError, OSError) as exc:
            status, message = "error", str(exc)
        except Exception as exc:
            log.exception("Unexpected error in the run sequence")
            status, message = "error", f"Unexpected error: {exc!r}"
        finally:
            if daq.acq_running:     # whatever else went wrong, the operator must know this
                message = (message or "The run ended") + (
                    ". ACQ off was not confirmed, the FECs may still be sending data: press Stop ACQ")
            info.update(status=status, message=message, end=time.time())
            try:
                self._save()
            except OSError as exc:
                message = f"{message or 'Run finished'}; run.json could not be written: {exc}"
            if message:
                self.message = f"Run {info['run']}: {message}"
                events.error(self.message)
            else:
                events.info(f"Run {info['run']} {status}")
            events.copy_to(None)
            self.state = "idle"

    async def _take_subrun(self, number: int, recorders: RecorderFactory):
        run = self._info["run"]
        self.state = "starting"
        self._check_disk()
        folder = self._dir / f"SubRun_{number:03d}"
        folder.mkdir()
        path = folder / f"Run_{run:04d}_SubRun_{number:03d}_{time.strftime('%Y%m%d-%H%M%S')}.pcapng"
        before = get_monitor().hist.summary()
        self._recorder = await recorders.open(path)
        recorder_name, start = self._recorder.name, time.time()
        acq_off = True
        try:
            if not (await daq.start_acq(reset=False, wait=True))["ok"]:
                raise RunError("Acquisition could not be started. See the log.")
            self._subrun_start = time.monotonic()
            self.state = "taking data"
            events.info(f"Subrun {number} is taking data ({recorder_name})")
            await self._take_data()
        finally:
            self.state, self._subrun_start = "stopping", None
            try:
                acq_off = await self._acq_off()
            finally:
                recorder, self._recorder = self._recorder, None
                self._write_rate = 0.0
                written = await recorder.stop()
            after = get_monitor().hist.summary()
            saved = await self._save_histograms(folder / archive.FILE)
            result = {"subrun": number, "file": str(path.relative_to(self._dir)),
                      "recorder": recorder_name, "start": start, "end": time.time(), **written,
                      "hits": after["total_hits"] - before["total_hits"],
                      "frames": after["total_frames"] - before["total_frames"],
                      "lost_frames": after["lost_frames"] - before["lost_frames"]}
            if saved:
                result["histograms"] = str(saved.relative_to(self._dir))
            self._info["subruns"].append(result)
            self._save()
            if not recorder.error and path.exists():
                processor.after_subrun(path, run, number)
            events.info(f"Subrun {number} finished: {result['hits']} hits, {result['bytes']} bytes, "
                        f"{result['lost_frames']} lost frames")
            if result["dropped"]:
                events.warning(f"{recorder_name} dropped {result['dropped']} packets")
        if recorder.error:
            raise RunError(f"Recording failed: {recorder.error}")
        if not acq_off:
            raise RunError("Acquisition could not be stopped")

    async def _take_data(self):
        length = self._info["subrun_length_s"]
        end = self._subrun_start + length if length else float("inf")
        last_time, last_size = time.monotonic(), 0
        while (now := time.monotonic()) < end and not self._stop.is_set():
            if self._recorder.error:
                raise RunError(f"Recording failed: {self._recorder.error}")
            if now - last_time >= 1:
                size = self._recorder.size
                self._write_rate = (size - last_size) / (now - last_time)
                last_time, last_size = now, size
                self._check_disk()
                left = self.time_left()
                if left is not None and left < TIME_LEFT_WARNING_S and not self._time_left_warned:
                    self._time_left_warned = True
                    events.warning(f"The disk will be full in about {left / 60:.0f} min at "
                                   f"{self._write_rate / 1e6:.1f} MB/s ({self._disk_free / 1e9:.1f} GB free)")
            await self._sleep(min(TICK_S, end - now))

    async def _save_histograms(self, path: Path) -> Path | None:
        """The histograms so far, next to the subrun file. A failure does not end the run."""
        try:
            await asyncio.to_thread(lambda: archive.save(get_monitor().hist.export(), path))
            return path
        except OSError as exc:
            events.warning(f"Histograms not saved: {exc}")
            return None

    async def _acq_off(self) -> bool:
        """Switch ACQ off and wait for the confirmation. True if it is off."""
        for _ in range(ACQ_OFF_ATTEMPTS):
            if not daq.acq_running or (await daq.stop_acq())["ok"]:
                return True
        return False

    async def _sleep(self, seconds: float):
        """Sleep that ends early when a stop is requested."""
        try:
            await asyncio.wait_for(self._stop.wait(), seconds)
        except TimeoutError:
            pass

    def _check_disk(self):
        free = self._disk_free = shutil.disk_usage(self._dir).free
        if free < MIN_FREE_BYTES:
            raise RunError(f"Only {free / 1e9:.1f} GB free in {settings.data_dir}")

    def _save(self):
        store.write_json(self._dir / "run.json", self._info)


run = RunController()
