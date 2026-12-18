"""
Makes captures with a known mapping, for tests and for trying the program without a detector:

    python tests/make_sample.py strips sample.pcapng      x: VMM 1.0–1.3, y: VMM 1.4–1.7, 256 strips each
    python tests/make_sample.py pads sample.pcapng        16 × 16 pads, VMM 1.0–1.3

Particles hit random places; each fires a few neighbouring strips or pads at the same time.
"""
import math
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vmmreco import geometry as geo  # noqa: E402
from vmmreco.capture import GRAY_DECODE  # noqa: E402

GRAY_ENCODE = np.argsort(GRAY_DECODE)
TRUE_STRIPS = geo.edit(geo.empty(), [{"op": "add_detector", "kind": "strips", "size": [256, 256], "detector": 0}] + [
    {"op": "place", "vmm": f"1.{v}", "detector": 0, "plane": v // 4, "start": 64 * (v % 4)} for v in range(8)])
TRUE_PADS = geo.edit(geo.empty(), [{"op": "add_detector", "kind": "pads", "size": [16, 16], "detector": 0}] + [
    {"op": "place_pads", "vmm": f"1.{v}", "detector": 0, "x": 8 * (v // 2), "y": 8 * (v % 2)} for v in range(4)])


def hits(geometry: dict, particles=20000, seed=1, width=0.9):
    """(clock cycle, vmm, channel, adc) of every hit of FEC 1, in order of time."""
    rng = np.random.default_rng(seed)
    d = geometry["detectors"][0]
    where = {}
    for e in geometry["vmms"]:
        for ch in range(64):
            if e["id0"][ch] >= 0:
                where[(e["plane"][ch], e["id0"][ch]) if e["id1"] is None else (e["id0"][ch], e["id1"][ch])] = \
                    (e["vmm"], ch)
    cycles = np.sort(rng.integers(5000, 5000 + particles * 400, particles))
    found = []
    for cycle in cycles.tolist():
        centre = [min(max(rng.normal(n / 2 - 0.5, n / 5), 0), n - 1) for n in d["size"]]
        charge = rng.normal(1500, 200)
        if d["kind"] == "strips":
            near = [((p, s), s - c) for p, c in enumerate(centre) for s in range(round(c) - 2, round(c) + 3)]
        else:
            near = [((x, y), math.hypot(x - centre[0], y - centre[1])) for x in range(round(centre[0]) - 1, round(centre[0]) + 2)
                    for y in range(round(centre[1]) - 1, round(centre[1]) + 2)]
        for place, distance in near:
            adc = int(charge * 0.45 * math.exp(-distance ** 2 / (2 * width ** 2)))
            if place in where and adc >= 40:
                found.append((cycle, *where[place], min(adc, 1023)))
    return found


def write(path, geometry: dict, **options):
    """A pcapng file; every frame starts with time markers of all VMMs."""
    frames, records, turn = [], [], None
    vmms = sorted({e["vmm"] for e in geometry["vmms"]})
    for cycle, vmm, ch, adc in hits(geometry, **options):
        if turn is None or cycle - turn >= 15 * 4096 or len(records) > 1200:
            if records:
                frames.append(b"".join(records))
            turn = cycle // 4096 * 4096
            records = [struct.pack(">IH", turn >> 10, v << 10 | turn & 0x3FF) for v in vmms]
        offset, bcid = divmod(cycle - turn, 4096)
        records.append(struct.pack(">IH", offset << 27 | vmm << 22 | adc << 12 | int(GRAY_ENCODE[bcid]),
                                   0xC000 | ch << 8 | 100))
    frames.append(b"".join(records))
    with open(path, "wb") as f:
        f.write(struct.pack("<IIIHHqI", 0x0A0D0D0A, 28, 0x1A2B3C4D, 1, 0, -1, 28))
        f.write(struct.pack("<IIHHII", 1, 20, 1, 0, 262144, 20))
        for i, body in enumerate(frames):
            payload = struct.pack(">IIII", i, 0x564D3300 | 1 << 4, 0, 0) + body
            packet = (b"\x02" + bytes(5) + b"\x02" + bytes(5) + b"\x08\x00"
                      + struct.pack(">BBHHHBBH4B4B", 0x45, 0, 28 + len(payload), 0, 0, 64, 17, 0,
                                    10, 0, 0, 1, 10, 0, 0, 3)
                      + struct.pack(">HHHH", 6006, 6006, 8 + len(payload), 0) + payload)
            padded = packet + bytes(-len(packet) % 4)
            time_us = 1_700_000_000_000_000 + i * 1000
            f.write(struct.pack("<IIIIIII", 6, 32 + len(padded), 0, time_us >> 32, time_us & 0xFFFFFFFF,
                                len(packet), len(packet)) + padded + struct.pack("<I", 32 + len(padded)))


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("strips", "pads"):
        sys.exit(__doc__)
    write(sys.argv[2], TRUE_STRIPS if sys.argv[1] == "strips" else TRUE_PADS)
