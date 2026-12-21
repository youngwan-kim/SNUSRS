"""
Simplified VMM3a chips for the simulated FEC: monitoring output, test pulses, noise and latency.

The true values (pedestals, trims, noise …) are attributes, so that tests can compare them with what
a calibration finds. Register positions are written out here on purpose and not imported from the
server, which would hide mistakes in its packing.
"""
import math
import os
import struct

import numpy as np

N_CH = 64
TEMPERATURE_MV = 660            # about 35 °C
TRUE_RESET_LATENCY, TRUE_TP_LATENCY = 50, 68
# bunch clock of the time stamps: 40 MHz for the RD51 firmware (SNUSRS_CLOCK_SOURCE=3), else 44.4 MHz
BC_MHZ = 40.0 if os.environ.get("SNUSRS_CLOCK_SOURCE") == "3" else 44.4444
MARKER_SPAN = 16 * 4096         # a hit's offset from its marker is 0–15 turns of the BC counter
HITS_PER_FRAME = 1400           # 8400 bytes of hits per frame, as before
PULSE_SLOPE = [0.129, 0.245, 0.728, 1.107, 1.476, 2.166, 2.925, 3.94]
PULSE_OFFSET = [172.1, 176.5, 175, 162, 156.5, 163.5, 151.33, 141.33]

_erfc = np.vectorize(math.erfc, otypes=[float])


def _bits(word: int, first: int, width: int) -> int:
    """Bits of a 32-bit word, bit 0 being the most significant one."""
    return word >> (32 - first - width) & ((1 << width) - 1)


def _reverse(value: int, width: int) -> int:
    return int(format(value, f"0{width}b")[::-1], 2)


class Chip:
    def __init__(self, seed: int):
        self.temperature_mv = TEMPERATURE_MV
        rng = np.random.default_rng(seed)
        self.pedestal = 170 + rng.normal(0, 4, N_CH)        # mV
        self.trim_step = 1 + rng.normal(0, 0.05, N_CH)      # mV per step of sd
        self.threshold_spread = rng.normal(0, 4, N_CH)      # mV, at trim 0
        self.noise = np.full(N_CH, 2.0)                     # mV
        self.dead = np.zeros(N_CH, bool)                    # channels that never fire
        self.pulse_gain = 1 + rng.normal(0, 0.01, N_CH)
        self.dac_offset = rng.normal(0, 3)
        self.words: dict[int, int] = {}

    def _word(self, index: int) -> int:
        return self.words.get(index, 0)

    def _channel(self, first: int, width: int = 1) -> np.ndarray:
        return np.array([_bits(self._word(3 + ch), first, width) for ch in range(N_CH)])

    @property
    def sdt(self):
        return _bits(self._word(69), 28, 4) << 6 | _bits(self._word(68), 0, 6)

    @property
    def pulser_dac(self):
        return _bits(self._word(68), 6, 10)

    @property
    def masked(self):
        return self._channel(12) == 1

    @property
    def threshold_mv(self) -> float:
        return 0.801 * self.sdt + 25.182 + self.dac_offset

    @property
    def pulser_mv(self) -> float:
        return 0.796 * self.pulser_dac + 30.615 + self.dac_offset

    @property
    def channel_threshold(self) -> np.ndarray:
        trims = np.array([_reverse(int(t), 5) for t in self._channel(14, 5)])
        return self.threshold_mv + self.threshold_spread - trims * self.trim_step

    @property
    def pulse_height(self) -> np.ndarray:
        gain = _bits(self._word(69), 19, 3)
        return self.pedestal + (PULSE_SLOPE[gain] * self.pulser_dac + PULSE_OFFSET[gain] - 170) \
            * self.pulse_gain

    def monitor_mv(self) -> float:
        """The signal on the monitoring output MO."""
        select = _bits(self._word(69), 7, 6)
        if _bits(self._word(69), 13, 1):        # scmx: one of the channels
            smx = _bits(self._word(3 + select), 13, 1)
            return self.channel_threshold[select] if smx else self.pedestal[select]
        return {1: self.pulser_mv, 2: self.threshold_mv, 3: 1200}.get(select, self.temperature_mv)

    def hits(self, pulses: int, seconds: float, rng) -> tuple[np.ndarray, np.ndarray]:
        """Number of test pulse hits and of noise hits per channel."""
        threshold, active = self.channel_threshold, ~self.masked & ~self.dead
        efficiency = 0.5 * _erfc((threshold - self.pulse_height) / (math.sqrt(2) * self.noise))
        noise_rate = 1e5 * np.exp(-np.clip(threshold - self.pedestal, 0, None) ** 2
                                  / (2 * self.noise ** 2))
        pulsed = rng.binomial(pulses, efficiency) * (active & (self._channel(10) == 1))
        return pulsed, rng.poisson(noise_rate * seconds) * active


def encode_hits(vmm, channel, adc, bcid, tdc, offset=0) -> bytes:
    """6-byte hit records. offset: clock cycles since the time marker, in units of 4096 (0–15)."""
    records = np.empty(len(channel), dtype=[("d1", ">u4"), ("d2", ">u2")])
    bcid = np.asarray(bcid, np.uint32)
    records["d1"] = (np.asarray(offset, np.uint32) << 27 | np.asarray(vmm, np.uint32) << 22
                     | np.asarray(adc, np.uint32) << 12 | bcid ^ bcid >> 1)
    records["d2"] = 0xC000 | np.asarray(channel, np.uint32) << 8 | np.asarray(tdc, np.uint32)
    return records.tobytes()


def encode_markers(vmms, cycle: int) -> bytes:
    """Time markers (6 bytes each) of these VMMs at a clock cycle: 42 bits, bit 15 of data2 is 0."""
    return b"".join(struct.pack(">IH", cycle >> 10 & 0xFFFFFFFF, vmm << 10 | cycle & 0x3FF) for vmm in vmms)


class Detector:
    """All chips behind one FEC. Chips appear when they are configured for the first time."""

    def __init__(self, pulse_rate: float = 1000.0):
        self.pulse_rate = pulse_rate
        self.source = None              # particles, see scenarios.py
        self.chips: dict[int, Chip] = {}        # by VMM number 0–15
        self._rng = np.random.default_rng(1)
        self._pulses = 0.0
        self.bc_mhz = BC_MHZ
        self.clock = 0                  # clock cycles since the start, as in the time markers

    def chip(self, number: int) -> Chip:
        if number not in self.chips:
            self.chips[number] = Chip(seed=100 + number)
        return self.chips[number]

    def configure(self, data: bytes):
        """A ConfigVMM command."""
        selected = struct.unpack_from(">I", data, 4)[0]
        words = dict(struct.iter_unpack(">II", data[16:]))
        for bit in range(16):
            if selected >> bit & 1:
                self.chip(bit ^ 1).words = words    # within a hybrid the bits are swapped

    def records(self, seconds: float, registers: dict[int, int]) -> list[bytes]:
        """Data of this period as payloads for data frames. registers: those of the FEC.

        Every hit gets a clock cycle within the period. Each frame starts with a time marker of
        every configured VMM, so that vmm-sdat can give the hits times and find clusters.
        """
        start, cycles = self.clock, max(int(round(seconds * self.bc_mhz * 1e6)), 1)
        self.clock += cycles
        self._pulses += self.pulse_rate * seconds
        pulses = int(self._pulses)
        self._pulses -= pulses
        pulse_bcid = (registers.get(9, 0) + TRUE_TP_LATENCY - registers.get(11, 0)) % 4096
        counter_lag = TRUE_RESET_LATENCY - registers.get(2, 0)
        # test pulses: at a fixed BCID, in turns of the BC counter within the period
        turns = np.arange(-(-start // 4096), (start + cycles) // 4096 + 1) * 4096 + pulse_bcid
        turns = turns[(turns >= start) & (turns < start + cycles)]
        pulse_cycles = np.sort(self._rng.choice(turns, pulses)) if len(turns) and pulses \
            else np.full(pulses, start + pulse_bcid)
        # signals of particles (see scenarios.py): {VMM: (channel, amplitude in mV, time in s, tdc)}
        signals = self.source.hits(seconds, self._rng) if self.source else {}
        parts = []
        for number, chip in self.chips.items():
            if not chip.words:
                continue
            pulsed, noise = chip.hits(pulses, seconds, self._rng)
            channel = np.repeat(np.tile(np.arange(N_CH), 2), np.concatenate([pulsed, noise]))
            n, n_pulsed = len(channel), int(pulsed.sum())
            cycle = start + self._rng.integers(0, cycles, n)
            if n_pulsed:
                cycle[:n_pulsed] = self._rng.choice(pulse_cycles, n_pulsed) if pulses else start + pulse_bcid
            adc = self._rng.integers(60, 200, n).astype(float)
            # test pulses: charge in proportion to the pulse height above the pedestal
            height = (chip.pulse_height - chip.pedestal)[channel[:n_pulsed]]
            adc[:n_pulsed] = height + self._rng.normal(0, 8, n_pulsed)
            tdc = self._rng.integers(40, 120, n)
            if number in signals:
                ch, amplitude, when, sig_tdc = signals[number]
                # only what passes the threshold of a channel that works and is not masked
                passes = (amplitude > (chip.channel_threshold - chip.pedestal)[ch]) & ~chip.masked[ch] & ~chip.dead[ch]
                channel = np.concatenate([channel, ch[passes]])
                adc = np.concatenate([adc, amplitude[passes]])
                when = np.minimum((np.asarray(when)[passes] * self.bc_mhz * 1e6).astype(np.int64), cycles - 1)
                cycle = np.concatenate([cycle, start + when])
                tdc = np.concatenate([tdc, sig_tdc[passes]])
            if not len(channel):
                continue
            adc = np.clip(adc, 0, 1023).astype(int)
            bcid = cycle % 4096
            if registers.get(1):                # debug_data_format: BC counter instead of charge
                counter = (bcid - counter_lag) % 4096
                adc, tdc = counter >> 8, counter & 0xFF
            parts.append((np.full(len(channel), number), channel, adc, tdc, cycle))
        if not parts:
            return []
        vmm, channel, adc, tdc, cycle = (np.concatenate(p) for p in zip(*parts))
        order = np.argsort(cycle, kind="stable")
        vmm, channel, adc, tdc, cycle = vmm[order], channel[order], adc[order], tdc[order], cycle[order]
        configured = sorted(number for number, chip in self.chips.items() if chip.words)
        marker = cycle // MARKER_SPAN * MARKER_SPAN
        out = []
        for first in np.flatnonzero(np.r_[True, marker[1:] != marker[:-1]]):
            last = np.searchsorted(marker, marker[first], side="right")
            for a in range(first, last, HITS_PER_FRAME):
                b = min(a + HITS_PER_FRAME, last)
                out.append(encode_markers(configured, int(marker[a]))
                           + encode_hits(vmm[a:b], channel[a:b], adc[a:b], cycle[a:b] % 4096, tdc[a:b],
                                         (cycle[a:b] - marker[a]) // 4096))
        return out
