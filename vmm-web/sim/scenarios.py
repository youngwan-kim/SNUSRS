"""
Simulation cases for the simulated FEC: what the chips see besides their own noise and test pulses.

    pulser    one hybrid, test pulses only (load configs/pulser.json)
    source    two strip planes, x on hybrid 0 and y on hybrid 1, under an Fe-55 source
    cosmics   the same planes, crossed by cosmic muons at random places
    faulty    an Fe-55 source lighting the whole area, with noisy and dead channels, for the
              noisy and dead channel finder

The two-plane cases go with configs/two_planes.json and this strip map (Live monitor → Strip map):

    -vmm  [[0,0,1,0],[0,0,1,1],[0,1,1,2],[0,1,1,3]]

A particle makes one cluster in each plane, at the same time. Its charge is shared between the
strips by a Gaussian, so that a cluster has a few strips; a strip gives a hit only above the
threshold of its channel. ADC counts are taken as mV above the pedestal, as for the test pulses.
"""
import math

import numpy as np

N_CH = 64
STRIPS = 2 * N_CH                   # per plane: two VMMs of one hybrid
LINKED = 0x5                        # hex digit of a linked hybrid in the link status word

_erf = np.vectorize(math.erf, otypes=[float])


class StripPlanes:
    """
    Two planes of STRIPS strips. Plane p is read by VMM 2p (strips 0–63) and VMM 2p+1 (64–127).

    place(n, rng)  → x, y of n particles in strips
    charge(n, rng) → their charge in ADC counts, summed over the strips of one plane
    width(n, rng)  → their cluster width (sigma, in strips)
    """

    def __init__(self, rate_hz: float, place, charge, width):
        self.rate_hz, self.place, self.charge, self.width = rate_hz, place, charge, width

    def hits(self, seconds: float, rng) -> dict[int, tuple]:
        """{VMM: (channel, amplitude in ADC counts, time in s since the start of the period, tdc)}"""
        n = rng.poisson(self.rate_hz * seconds)
        if not n:
            return {}
        x, y = self.place(n, rng)
        charge, width = self.charge(n, rng), self.width(n, rng)
        when, tdc = np.sort(rng.uniform(0, seconds, n)), rng.integers(40, 200, n)      # time in the period, s
        hits = [self._plane(0, x, charge, width, when, tdc, rng),
                self._plane(1, y, charge, width, when, tdc, rng)]
        out = {}
        for vmm_offset, (strip, amplitude, b, t) in enumerate(hits):
            for half in (0, 1):
                keep = strip // N_CH == half
                out[2 * vmm_offset + half] = (strip[keep] % N_CH, amplitude[keep], b[keep], t[keep])
        return out

    @staticmethod
    def _plane(plane, centre, charge, width, when, tdc, rng):
        # each plane gets about half of the charge, with some spread between the two
        charge = charge * rng.normal(1, 0.08, len(charge)) / 2
        reach = np.ceil(3 * width).astype(int) + 1
        event = np.repeat(np.arange(len(centre)), 2 * reach + 1)
        strip = np.concatenate([np.arange(-r, r + 1) for r in reach]) + np.round(centre[event]).astype(int)
        inside = (strip >= 0) & (strip < STRIPS)
        event, strip = event[inside], strip[inside]
        # share of the charge on the strip: the Gaussian integrated over its width
        z = lambda edge: (edge - centre[event]) / (math.sqrt(2) * width[event])
        share = 0.5 * (_erf(z(strip + 0.5)) - _erf(z(strip - 0.5)))
        amplitude = charge[event] * share + rng.normal(0, 3, len(event))         # 3 counts of noise
        time_spread = rng.integers(-3, 4, len(event))
        return strip, amplitude, when[event], np.clip(tdc[event] + time_spread, 0, 255)


def fe55(rate_hz=2000.0, spot=(64.0, 64.0), spot_sigma=12.0, flood=False) -> StripPlanes:
    """5.9 keV photons on a spot, or over the whole area (flood); 15 % of them in the argon escape
    peak at about half the charge."""
    def place(n, rng):
        if flood:
            return rng.uniform(0, STRIPS - 1, n), rng.uniform(0, STRIPS - 1, n)
        return rng.normal(spot[0], spot_sigma, n), rng.normal(spot[1], spot_sigma, n)

    def charge(n, rng):
        escape = rng.random(n) < 0.15
        peak = np.where(escape, 0.5, 1.0) * 1000
        return rng.normal(peak, 0.085 * peak)       # about 20 % FWHM

    return StripPlanes(rate_hz, place, charge, lambda n, rng: np.clip(rng.normal(0.8, 0.15, n), 0.4, None))


def muons(rate_hz=100.0) -> StripPlanes:
    """Cosmic muons over the whole area. The charge follows a Landau-like (Moyal) distribution;
    inclined tracks make wider clusters."""
    def place(n, rng):
        return rng.uniform(0, STRIPS - 1, n), rng.uniform(0, STRIPS - 1, n)

    def charge(n, rng):
        moyal = -np.log(rng.normal(0, 1, n) ** 2)        # Moyal: -ln of a χ² with one degree of freedom
        return np.clip(800 * (1 + 0.25 * moyal), 100, 4000)

    return StripPlanes(rate_hz, place, charge, lambda n, rng: 1.0 + rng.exponential(0.8, n))


# Faults of the faulty case: {VMM: [channels]}
NOISY = {0: [10, 11], 1: [40]}
DEAD = {2: [20, 21, 22, 23], 3: [5]}
NOISY_MV = 12.0                     # noise of a noisy channel; normal ones have 2 mV


def apply(simulator, name: str) -> str:
    """Set up the simulator for one case; returns a description."""
    detector = simulator.detector
    if name == "pulser":
        return "one hybrid, test pulses as configured; load configs/pulser.json"
    if name not in ("source", "cosmics", "faulty"):
        raise ValueError(f"unknown case {name}: pulser, source, cosmics or faulty")
    simulator.links = LINKED | LINKED << 4             # hybrids 0 and 1
    detector.pulse_rate = 0.0
    detector.source = {"source": fe55(), "cosmics": muons(), "faulty": fe55(flood=True)}[name]
    if name == "faulty":
        for vmm, channels in NOISY.items():
            detector.chip(vmm).noise[channels] = NOISY_MV
        for vmm, channels in DEAD.items():
            detector.chip(vmm).dead[channels] = True
    what = {"source": "an Fe-55 source", "cosmics": "cosmic muons",
            "faulty": f"an Fe-55 source over the whole area, noisy channels {NOISY} and dead channels {DEAD} (by VMM)"}[name]
    return f"two strip planes (hybrids 0 and 1) with {what}; load configs/two_planes.json"
