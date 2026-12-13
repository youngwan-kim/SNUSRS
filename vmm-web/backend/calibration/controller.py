"""
Runs one calibration at a time. Afterwards, also after an error or Stop, the active configuration
is sent again. Results change the active configuration only when the user applies them.
"""
import asyncio
import copy
import json
import logging
import time

from acquisition.monitor import get_monitor
from calibration.bench import Bench, CalibrationError, Stopped
from calibration.routines import KINDS, Params
from core.events import events
from core.settings import settings
from core.state import DaqError, daq

log = logging.getLogger(__name__)


class Calibration:
    def __init__(self):
        self.kind: str | None = None
        self.progress, self.step = 0.0, ""
        self.message: str | None = None         # why the last calibration gave no result
        self.result: dict | None = None         # what is written to the result file
        self._result_id = 0
        self._revision = None                   # configuration the result belongs to
        self._applied = False
        self._stop = asyncio.Event()
        self._task: asyncio.Task | None = None

    @property
    def active(self) -> bool:
        return self._task is not None and not self._task.done()

    def public(self) -> dict:
        changes = bool(self.result and self.result["changes"])
        return {
            "active": self.active,
            "stopping": self.active and self._stop.is_set(),
            "kind": self.kind,
            "progress": round(self.progress, 3),
            "step": self.step,
            "message": self.message,
            "result_id": self._result_id if self.result else None,
            "applied": self._applied,
            "can_apply": changes and not self._applied and self._revision == daq.revision,
        }

    def start(self, kind: str, params: Params):
        if daq.config is None:
            raise DaqError("Load a configuration first")
        if daq.acq_running:
            raise DaqError("Stop acquisition first")
        if daq.busy or self.active:
            raise DaqError(f"Please wait: {daq.busy or 'calibration'} in progress")
        self.kind, self.progress, self.step, self.message = kind, 0.0, "Configuring", None
        self._stop.clear()
        self._task = asyncio.create_task(self._run(kind, params))

    def stop(self):
        if not self.active:
            raise DaqError("No calibration is in progress")
        self._stop.set()

    async def shutdown(self):
        if self.active:
            events.warning("Server is stopping: ending the calibration")
            self._stop.set()
            await self._task

    def apply(self) -> dict:
        """Write the result to the active configuration. It is neither sent nor saved by this."""
        if not self.result or not self.result["changes"]:
            raise DaqError("There is no calibration result to apply")
        if self._applied:
            raise DaqError("This result was already applied")
        if self._revision != daq.revision:
            raise DaqError("The configuration was changed after the calibration. Repeat it.")
        config = copy.deepcopy(daq.config)
        for change in self.result["changes"]:
            target = next(f for f in config["fecs"] if f["fec"] == change["fec"])
            if change["hybrid"] is not None:
                hybrid = next(h for h in target["hybrids"] if h["hybrid"] == change["hybrid"])
                target = hybrid[f"vmm{change['vmm']}"]
            target.update(change["values"])
            for name, values in change["channels"].items():
                for ch, value in enumerate(values):
                    target.setdefault(f"channel{ch:02d}", {})[name] = value
        daq.set_config(config, None)
        self._applied = True
        events.info(f"{KINDS[self.result['kind']].title}: result applied to the configuration")
        return {"revision": daq.revision}

    # ── sequence ─────────────────────────────────────────────────────────────

    def _set_progress(self, fraction: float, step: str):
        self.progress, self.step = fraction, step

    async def _run(self, kind: str, params: Params):
        title = KINDS[kind].title
        try:
            async with daq.operation(title):
                events.info(f"{title} started")
                revision = daq.revision
                try:
                    bench = Bench(daq.config, self._set_progress, self._stop)
                    await bench.send_all()
                    result, changes = await KINDS[kind].routine(bench, params)
                finally:
                    self._set_progress(1, "Restoring the configuration")
                    await self._restore()
                if bench.lost_frames:
                    events.warning(f"{title}: {bench.lost_frames} frames were lost, the counts are too low")
                self.result = {"kind": kind, "title": title, "time": time.time(),
                               "params": params.model_dump(), "config_name": daq.config_name,
                               "lost_frames": bench.lost_frames, "result": result, "changes": changes}
                self._result_id += 1
                self._revision, self._applied = revision, False
                self._save()
        except Stopped:
            self.message = "Stopped"
            events.warning(f"{title} stopped")
        except (CalibrationError, DaqError, ValueError) as exc:     # ValueError: register value too large
            self.message = str(exc)
            events.error(f"{title}: {exc}")
        except Exception as exc:
            log.exception("Unexpected error in a calibration")
            self.message = f"Unexpected error: {exc!r}"
            events.error(f"{title}: {self.message}")
        finally:
            self.progress, self.step = 0.0, ""

    @staticmethod
    async def _restore():
        if daq.acq_running:             # ACQ off failed; configuring would disturb the data
            daq.configured_revision = None
            return
        get_monitor().hist.reset()      # calibration hits do not belong to the live monitor
        get_monitor().hist.freeze()
        if not (await daq.send_config())["ok"]:
            events.error("The configuration could not be restored. Configure the FECs again.")

    def _save(self):
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.result["time"]))
        path = settings.data_dir / "calibration" / f"{stamp}_{self.result['kind']}.json"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self.result, indent=1))
            events.info(f"{self.result['title']} finished, saved as {path}")
        except OSError as exc:
            events.error(f"The calibration result could not be saved: {exc}")


calibration = Calibration()
