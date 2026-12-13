"""
What the calibration routines work with: a copy of the configuration, the chips in it, the
on-hybrid ADC and short acquisitions. Nothing here touches the active configuration.
"""
import asyncio
import copy
import time

import numpy as np

from acquisition.monitor import N_CH, N_VMM, get_monitor
from core.settings import settings
from core.state import DRAIN_S, daq
from fec.config_module import FECController
from fec.i2c import read_adc_mv
from fec.socket import get_fec_socket

SETTLE_S = 0.05         # between a new setting and its measurement
MAX_FAILURES = 3        # ADC readings in a row
ACQ_OFF_ATTEMPTS = 3
BCIDS = 4096


class CalibrationError(Exception):
    """Ends the calibration. The message is shown to the user."""


class Stopped(Exception):
    """The user pressed Stop."""


class Chip:
    """One VMM in the working copy of the configuration."""

    def __init__(self, fec: dict, hybrid: dict, index: int):
        self.fec, self.hybrid, self.index = fec, hybrid, index
        self.regs = hybrid[f"vmm{index}"]
        self.number = 2 * hybrid["hybrid"] + index          # as in the data: 0–15
        self.label = f"FEC {fec['fec']} VMM {self.number}"
        self.key = f"{fec['fec']}.{self.number}"            # same as in the live monitor

    def channel(self, ch: int) -> dict:
        return self.regs.setdefault(f"channel{ch:02d}", {})

    def get(self, name: str) -> list[int]:
        return [int(self.channel(ch).get(name, 0)) for ch in range(N_CH)]

    def set(self, name: str, value: int):
        for ch in range(N_CH):
            self.channel(ch)[name] = value

    def change(self, values: dict | None = None, channels: dict | None = None) -> dict:
        """New register values to offer to the user, see Calibration.apply."""
        return {"fec": self.fec["fec"], "hybrid": self.hybrid["hybrid"], "vmm": self.index,
                "values": values or {}, "channels": channels or {}}


class HitCounter:
    """Hits per channel of every VMM."""

    def __init__(self):
        self._counts: dict[str, np.ndarray] = {}

    def add(self, frame, ip: str):
        counts = self._counts.setdefault(ip, np.zeros((N_VMM, N_CH), np.int64))
        flat = (frame.vmm % N_VMM).astype(np.int64) * N_CH + frame.channel
        counts += np.bincount(flat, minlength=counts.size).reshape(counts.shape)

    def of(self, chip: Chip) -> np.ndarray:
        counts = self._counts.get(chip.fec["ip_fec"])
        return counts[chip.number] if counts is not None else np.zeros(N_CH, np.int64)


class ChargeCounter(HitCounter):
    """Hits, and sum and sum of squares of the ADC, per channel of every VMM."""

    def __init__(self):
        super().__init__()
        self._sums: dict[str, np.ndarray] = {}      # [vmm, channel, (sum, sum of squares)]

    def add(self, frame, ip: str):
        super().add(frame, ip)
        sums = self._sums.setdefault(ip, np.zeros((N_VMM * N_CH, 2)))
        flat = (frame.vmm % N_VMM).astype(np.int64) * N_CH + frame.channel
        adc = frame.adc.astype(float)
        sums[:, 0] += np.bincount(flat, weights=adc, minlength=N_VMM * N_CH)
        sums[:, 1] += np.bincount(flat, weights=adc * adc, minlength=N_VMM * N_CH)

    def charge(self, chip: Chip) -> tuple[np.ndarray, np.ndarray]:
        """Mean and RMS of the ADC per channel; NaN without hits."""
        hits = self.of(chip).astype(float)
        sums = self._sums.get(chip.fec["ip_fec"])
        if sums is None:
            return np.full(N_CH, np.nan), np.full(N_CH, np.nan)
        part = sums[chip.number * N_CH:(chip.number + 1) * N_CH]
        with np.errstate(invalid="ignore", divide="ignore"):
            mean = part[:, 0] / hits
            rms = np.sqrt(np.maximum(part[:, 1] / hits - mean ** 2, 0))
        return mean, rms


class BcidOffsets:
    """
    BCID of one channel relative to a reference, for the latency calibrations.
    reference: a BCID, or None for the BC counter that the FEC writes into the low 4 ADC bits and
    the TDC when debug_data_format is on.
    """

    def __init__(self, channel: int, reference: int | None):
        self.channel, self.reference = channel, reference
        self._offsets: dict[tuple[str, int], list[np.ndarray]] = {}

    def add(self, frame, ip: str):
        mine = frame.channel == self.channel
        bcid = frame.bcid[mine].astype(int)
        if self.reference is None:
            reference = 256 * (frame.adc[mine].astype(int) & 0xF) + frame.tdc[mine].astype(int)
        else:
            reference = self.reference
        # the counters wrap around: 4095 is one before 0
        offsets = (bcid - reference + BCIDS // 2) % BCIDS - BCIDS // 2
        vmm = frame.vmm[mine] % N_VMM
        for v in np.unique(vmm):
            self._offsets.setdefault((ip, int(v)), []).append(offsets[vmm == v])

    def of(self, chip: Chip) -> np.ndarray:
        parts = self._offsets.get((chip.fec["ip_fec"], chip.number))
        return np.concatenate(parts) if parts else np.empty(0, int)


class Bench:
    def __init__(self, config: dict, progress, stop: asyncio.Event):
        self.config = copy.deepcopy(config)
        self.progress = progress            # progress(fraction, text)
        self._stop = stop
        self._failures = 0
        self.lost_frames = 0
        self.controllers = {f["fec"]: FECController(f, get_fec_socket())
                            for f in self.config["fecs"]}
        self.chips = [Chip(fec, hybrid, index) for fec in self.config["fecs"]
                      for hybrid in fec.get("hybrids", []) for index in (0, 1)
                      if f"vmm{index}" in hybrid]
        if not self.chips:
            raise CalibrationError("The configuration contains no VMM")

    def select(self, key: str) -> list[Chip]:
        """The chip with this key, or every chip for "all"."""
        chips = [c for c in self.chips if key in ("all", c.key)]
        if not chips:
            raise CalibrationError(f"VMM {key} is not in the configuration")
        return chips

    def check(self):
        if self._stop.is_set():
            raise Stopped

    async def sleep(self, seconds: float):
        try:
            await asyncio.wait_for(self._stop.wait(), seconds)
        except TimeoutError:
            return
        raise Stopped

    async def send_all(self):
        """Send the complete working copy."""
        self.check()
        for number, controller in self.controllers.items():
            results = await controller.configure_all(settings.clock_source)
            failed = [step for step, ok in results.items() if not ok]
            if failed:
                raise CalibrationError(f"FEC {number}: no reply to {', '.join(failed)}")

    async def send(self, chip: Chip):
        self.check()
        controller = self.controllers[chip.fec["fec"]]
        for _ in range(2):
            if await controller.config_vmm(chip.hybrid["hybrid"], chip.index):
                return
        raise CalibrationError(f"{chip.label} does not answer")

    async def measure(self, chip: Chip, monitor: int) -> int | None:
        """
        Send the chip's registers with this signal on the monitoring output (sm5_sm0: 0–63 channel,
        64 pulser DAC, 65 threshold DAC) and read it in mV. None if the reading failed.
        """
        chip.regs["sm5_sm0"] = monitor
        await self.send(chip)
        await self.sleep(SETTLE_S)
        mv = await asyncio.to_thread(read_adc_mv, chip.fec["ip_fec"], chip.hybrid["hybrid"], chip.index)
        self._failures = self._failures + 1 if mv is None else 0
        if self._failures >= MAX_FAILURES:
            raise CalibrationError(f"The ADC of {chip.label} cannot be read")
        return mv

    async def acquire(self, collector, seconds: float, fecs: list[int] | None = None) -> float:
        """Take data into the collector. Returns the time ACQ was on."""
        self.check()
        monitor = get_monitor()
        controllers = [c for n, c in self.controllers.items() if fecs is None or n in fecs]
        monitor.frame_sink = collector.add
        try:
            try:
                monitor.start(reset=True)
            except OSError as exc:
                raise CalibrationError(
                    f"Cannot listen on data port {settings.data_port}: {exc}") from None
            # A FEC switches between sending a command and its reply, so the middle is the best guess
            sent = time.monotonic()
            try:
                for controller in controllers:
                    if not await controller.acq_on():
                        raise CalibrationError(f"{controller.ip} did not confirm ACQ on")
                start = (sent + time.monotonic()) / 2
                await self.sleep(seconds)
            finally:
                sent = time.monotonic()
                await self._acq_off(controllers)
            duration = (sent + time.monotonic()) / 2 - start
            await asyncio.sleep(DRAIN_S)
        finally:
            await asyncio.to_thread(monitor.stop)
            monitor.frame_sink = None
        self.lost_frames += monitor.hist.summary()["lost_frames"]
        return duration

    @staticmethod
    async def _acq_off(controllers: list[FECController]):
        silent = []
        for controller in controllers:
            for _ in range(ACQ_OFF_ATTEMPTS):
                if await controller.acq_off():
                    break
            else:
                silent.append(controller.ip)
        if silent:
            daq.acq_running = True      # as far as we know; makes Stop ACQ available
            raise CalibrationError(f"ACQ off was not confirmed by {', '.join(silent)}. "
                                   "The FECs may still be sending data: press Stop ACQ")
