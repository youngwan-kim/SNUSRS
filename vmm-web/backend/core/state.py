"""
The DAQ state, owned by the server and shared by every client: the active configuration, what is
known about the hardware, and whether acquisition is on.
"""
import asyncio
import copy
import time
from contextlib import asynccontextmanager

from acquisition.monitor import get_monitor
from config import history as config_history
from core.events import events
from core.settings import settings
from fec.config_module import FECController
from fec.i2c import mv_to_temperature, read_adc_mv, read_hybrid_info
from fec.socket import get_fec_socket

LINKED = 3              # link states 3–5 mean linked, as in vmmsc
DRAIN_S = 0.3           # wait for data still on the way after ACQ off
MONITOR_NAMES = {64: "Pulser DAC", 65: "Threshold DAC", 66: "Bandgap", 67: "Temperature"}
TEMPERATURE = 67        # sm5_sm0 that puts the temperature on the monitoring output


class DaqError(Exception):
    """The request cannot be carried out in the present state. Shown to the user."""


class StaleConfig(DaqError):
    """The configuration was changed by someone else in the meantime."""


def validate_config(config: dict):
    """Reject configurations that cannot be sent, before they become active."""
    fecs = config.get("fecs") if isinstance(config, dict) else None
    if not isinstance(fecs, list) or not fecs:
        raise DaqError("The configuration contains no FEC")
    for key, name in (("fec", "number"), ("ip_fec", "IP address")):
        values = [f.get(key) for f in fecs]
        if None in values or "" in values:
            raise DaqError(f"A FEC has no {name}")
        if len(set(values)) != len(values):
            raise DaqError(f"Two FECs have the same {name}")
    for fec in fecs:
        numbers = [h.get("hybrid") for h in fec.get("hybrids", [])]
        if len(set(numbers)) != len(numbers) or any(n not in range(8) for n in numbers):
            raise DaqError(f"FEC {fec['fec']}: hybrid numbers must be unique and within 0–7")


class Daq:
    def __init__(self):
        self.config: dict | None = None
        self.config_name: str | None = None
        self.revision = 0               # changes whenever the configuration changes
        self.configured_revision: int | None = None
        self.acq_running = False
        self.busy: str | None = None    # name of the operation in progress
        # FEC number → {"reachable", "hybrids": {n: state}, "links", "system", "hybrid_info": {n: …}}
        self.fecs: dict[str, dict] = {}
        self.readings: dict | None = None       # last ADC readings: {"time", "values"}
        self._lock = asyncio.Lock()

    # ── configuration ────────────────────────────────────────────────────────

    def set_config(self, config: dict, name: str | None, base_revision: int | None = None):
        """Make a configuration active. base_revision is the one the edit started from."""
        if base_revision is not None and base_revision != self.revision:
            raise StaleConfig("The configuration was changed by another client. Reload it first.")
        validate_config(config)
        if self.acq_running:
            raise DaqError("Stop acquisition before changing the configuration")
        if self.busy:
            raise DaqError(f"Please wait: {self.busy} in progress")
        if config == self.config:
            self.config_name = name or self.config_name
            return
        self.config = copy.deepcopy(config)
        self.config_name = name or self.config_name
        self.revision += 1
        known = {str(f["fec"]): {str(h["hybrid"]) for h in f.get("hybrids", [])}
                 for f in config["fecs"]}
        old = self.fecs
        self.fecs = {
            number: {"reachable": old.get(number, {}).get("reachable"),
                     "links": old.get(number, {}).get("links"),
                     "system": old.get(number, {}).get("system"),
                     "hybrids": dict.fromkeys(hybrids, "unknown"),
                     "hybrid_info": {h: i for h, i in old.get(number, {}).get("hybrid_info", {}).items()
                                     if h in hybrids}}
            for number, hybrids in known.items()
        }

    def public(self) -> dict:
        return {
            "config_name": self.config_name,
            "revision": self.revision,
            "configured": self.config is not None and self.configured_revision == self.revision,
            "acq_running": self.acq_running,
            "busy": self.busy,
            "fecs": copy.deepcopy(self.fecs),
            "readings": self.readings,
            "stats": get_monitor().hist.summary() if self.config else None,
        }

    # ── operations on the hardware ───────────────────────────────────────────

    @asynccontextmanager
    async def operation(self, name: str, while_running: bool = False, wait: bool = False):
        """
        Only one operation at a time; by default none while acquisition is on.
        wait: queue behind the current operation instead of being refused.
        """
        if self.config is None:
            raise DaqError("Load a configuration first")
        if self.acq_running and not while_running:
            raise DaqError(f"Stop acquisition first: {name} would disturb data taking")
        if self._lock.locked() and not wait:
            raise DaqError(f"Please wait: {self.busy} in progress")
        async with self._lock:
            self.busy = name
            try:
                yield
            finally:
                self.busy = None

    def controllers(self) -> list[tuple[str, FECController]]:
        sock = get_fec_socket()
        return [(str(f["fec"]), FECController(f, sock)) for f in self.config["fecs"]]

    def _set_hybrids(self, number: str, state: str):
        hybrids = self.fecs[number]["hybrids"]
        hybrids.update(dict.fromkeys(hybrids, state))

    async def ping(self) -> dict:
        async with self.operation("ping", while_running=True):
            fecs = self.controllers()
            answers = await asyncio.gather(*(c.ping() for _, c in fecs))
            for (number, c), ok in zip(fecs, answers):
                self.fecs[number]["reachable"] = ok
                (events.info if ok else events.error)(
                    f"FEC {number} ({c.ip}) {'answers' if ok else 'does not answer'} to ping")
            return {"ok": all(answers)}

    async def check_links(self) -> dict:
        async with self.operation("link check", while_running=True):
            return await self.link_status(quiet=False)

    async def link_status(self, quiet: bool) -> dict:
        """
        Read the link status, and the firmware and IDs of what is new. The caller must be inside an
        operation. quiet: log only what changed.
        """
        ok = True
        for number, controller in self.controllers():
            reply = await controller.check_link_status()
            state = self.fecs[number]
            before = (state["reachable"], state["links"])
            state["reachable"] = reply["ok"]
            if not reply["ok"]:
                ok = False
                state["links"] = None
                if not quiet or before[0] is not False:
                    events.error(f"FEC {number}: link status failed ({reply['error']})")
                continue
            state["links"] = reply["links"]
            down = [h for h in state["hybrids"] if reply["links"][int(h)] < LINKED]
            for h, old in state["hybrids"].items():
                if h in down:
                    state["hybrids"][h] = "error"
                    state["hybrid_info"].pop(h, None)       # it may come back as another hybrid
                elif old in ("unknown", "error"):
                    state["hybrids"][h] = "linked"
            ok = ok and not down
            if not quiet or before != (True, reply["links"]):
                text = ", ".join(f"H{h}={reply['links'][int(h)]}" for h in state["hybrids"])
                (events.warning if down else events.info)(f"FEC {number} link status: {text}")
            await self._read_info(number, controller, [h for h in state["hybrids"] if h not in down])
        return {"ok": ok}

    async def _read_info(self, number: str, controller: FECController, linked: list[str]):
        """Firmware versions and hybrid IDs, read once, as vmmsc does in its link check."""
        state = self.fecs[number]
        if state["system"] is None and (system := await controller.read_system()):
            state["system"] = system
            events.info(f"FEC {number}: firmware {system['firmware']}, MAC {system['mac']}")
        loop = asyncio.get_running_loop()
        for h in linked:
            if h in state["hybrid_info"]:
                continue
            info = await loop.run_in_executor(None, read_hybrid_info, controller.ip, int(h))
            if info:
                state["hybrid_info"][h] = info
                events.info(f"FEC {number} hybrid {h}: firmware {info['firmware']}, "
                            f"position {info['geo']}, ID {info['id']}")

    def hardware(self) -> dict:
        """What is known about the hardware, for run.json."""
        return {number: {k: copy.deepcopy(fec[k]) for k in ("system", "links", "hybrid_info")}
                for number, fec in self.fecs.items()}

    async def configure(self, wait: bool = False) -> dict:
        async with self.operation("configuration", wait=wait):
            result = await self.send_config()
            try:
                config_history.record(self.config, self.config_name)
            except OSError as exc:
                events.warning(f"Configuration not added to the history: {exc}")
            return result

    async def send_config(self) -> dict:
        """Send the active configuration. The caller must be inside an operation."""
        revision, all_ok = self.revision, True
        for number, controller in self.controllers():
            try:
                results = await controller.configure_all(settings.clock_source)
            except ValueError as exc:       # a register value that does not fit
                self._set_hybrids(number, "error")
                self.configured_revision = None
                raise DaqError(f"FEC {number}: {exc}") from None
            self.fecs[number]["reachable"] = results["config_fec"]
            failed = [step for step, ok in results.items() if not ok]
            for h in self.fecs[number]["hybrids"]:
                steps = (f"config_hybrid_{h}", f"config_vmm_{h}_0", f"config_vmm_{h}_1")
                good = results["config_fec"] and all(results.get(s, False) for s in steps)
                self.fecs[number]["hybrids"][h] = "cfg" if good else "error"
            if failed:
                all_ok = False
                events.error(f"FEC {number}: no reply to {', '.join(failed)}")
            else:
                events.info(f"FEC {number} configured")
        self.configured_revision = revision if all_ok else None
        return {"ok": all_ok}

    async def reset(self) -> dict:
        async with self.operation("reset"):
            self.configured_revision = None
            for number, controller in self.controllers():
                ok = await controller.reset_fec()
                self._set_hybrids(number, "unknown")
                # a FEC may restart before it answers, so a missing reply is not an error
                events.info(f"FEC {number} reset sent" + ("" if ok else " (no reply)"))
            return {"ok": True}

    async def start_acq(self, reset: bool = True, wait: bool = False) -> dict:
        """reset: clear the histograms."""
        async with self.operation("acquisition start", wait=wait):
            if self.configured_revision != self.revision:
                raise DaqError("Configure the FECs first: the active configuration was not sent yet")
            try:
                get_monitor().start(reset)
            except OSError as exc:
                raise DaqError(f"Cannot listen on data port {settings.data_port}: {exc}") from None
            fecs = self.controllers()
            failed = [number for number, c in fecs if not await c.acq_on()]
            if failed:
                # a missing reply does not prove that ACQ is off, so switch every FEC off again
                for _, controller in fecs:
                    await controller.acq_off()
                get_monitor().stop()
                events.error(f"Acquisition not started: no reply from FEC {', '.join(failed)}")
                return {"ok": False}
            self.acq_running = True
            for number, _ in fecs:
                self._set_hybrids(number, "acq")
            events.info("Acquisition started")
            return {"ok": True}

    async def stop_acq(self, force: bool = False) -> dict:
        """
        Always allowed, also when the server believes acquisition is off.
        force: regard acquisition as stopped even if a FEC does not confirm, e.g. after power loss.
        """
        async with self.operation("acquisition stop", while_running=True, wait=True):
            failed = [number for number, c in self.controllers() if not await c.acq_off()]
            if failed:
                # keep the state "running": data may still be arriving, and the user must know
                events.error(f"ACQ off not confirmed by FEC {', '.join(failed)}")
                if not force:
                    return {"ok": False}
                events.warning("Acquisition marked as stopped without confirmation")
                self.configured_revision = None
            was_running, self.acq_running = self.acq_running, False
            if was_running:
                await asyncio.sleep(DRAIN_S)
            get_monitor().stop()
            if was_running:
                for number in self.fecs:
                    self._set_hybrids(number, "unknown" if failed else "cfg")
                stats = get_monitor().hist.summary()
                events.info(f"Acquisition stopped: {stats['total_hits']} hits in the histograms, "
                            f"{stats['lost_frames']} lost frames")
            return {"ok": True}

    async def read_monitor_adc(self) -> dict:
        async with self.operation("ADC read", while_running=True):
            return await self.read_adc()

    async def read_adc(self, skip: set[str] = frozenset()) -> dict:
        """
        Read the MO output of every VMM, whatever signal its sm5_sm0 selects. The caller must be
        inside an operation. skip: FEC numbers not to ask, e.g. because they do not answer.
        Keys are "fec.hybrid.vmm".
        """
        loop = asyncio.get_running_loop()
        readings = {}
        for fec in self.config["fecs"]:
            if str(fec["fec"]) in skip:
                continue
            for hybrid in fec.get("hybrids", []):
                for vmm in (0, 1):
                    if f"vmm{vmm}" not in hybrid:
                        continue
                    select = int(hybrid[f"vmm{vmm}"].get("sm5_sm0", TEMPERATURE))
                    mv = await loop.run_in_executor(
                        None, read_adc_mv, fec["ip_fec"], hybrid["hybrid"], vmm)
                    readings[f"{fec['fec']}.{hybrid['hybrid']}.{vmm}"] = {
                        "signal": MONITOR_NAMES.get(select, f"Channel {select}"),
                        "raw_mv": mv,
                        "temp_c": (round(mv_to_temperature(mv), 1)
                                   if mv is not None and select == TEMPERATURE else None),
                    }
        self.readings = {"time": time.time(), "values": readings}
        return {"ok": all(r["raw_mv"] is not None for r in readings.values()),
                "readings": readings}


daq = Daq()
