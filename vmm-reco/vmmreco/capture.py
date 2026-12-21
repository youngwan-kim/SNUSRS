"""
Reads the hits of a pcapng or pcap file of VMM3a/SRS data, for previews and checks.

The hits and their times follow ParserSRS.cpp and convertFile.cpp of vmm-sdat (data format SRS):

    time = marker * bc + offset * 4096 * bc  +  bcid * bc + 1.5 * bc - tdc * tac / 255

The marker is the last time marker of the same VMM before the hit.
"""
import mmap
import shutil
import struct
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

N_FEC, N_VMM, N_CH = 16, 16, 64
N_CHANNELS = N_FEC * N_VMM * N_CH       # size of arrays with one entry per channel
MAX_HITS = 2_000_000                    # read from a file by default

ID_DATA, ID_NO_DATA = 0x564D33, 0x564133        # "VM3", "VA3"
END_OF_FRAME = 0xFAFAFAFA
_MAXIROC = b"MAXIVMM"
_FRAME_HEADER, _RECORD_SIZE = 16, 6
_ETHERNET = 1
_RECORD = np.dtype([("d1", ">u4"), ("d2", ">u2")])

# GRAY_DECODE[gray code] = binary value, for the 12-bit BCID
GRAY_DECODE = np.arange(4096, dtype=np.uint16)
for _shift in (8, 4, 2, 1):
    GRAY_DECODE ^= GRAY_DECODE >> _shift


class CaptureError(ValueError):
    """The file cannot be read as VMM3a/SRS data. Shown to the user."""


SNAPLEN = 262144
ZERO_SNAPLEN = ("recorded with packet size limit 0 (built-in recorder of vmm-web before the fix): convertFile "
                "reads no packet of it on macOS, so vmmreco converts a corrected copy")


def zero_snaplen(data) -> list[tuple[int, str]]:
    """(position, byte order) of every packet size limit (snaplen) that is 0, in a pcapng or pcap file.
    libpcap of macOS skips every packet of such a file; vmm-web's built-in recorder wrote them before 2026-12-21."""
    head = bytes(data[:4])
    for order in "<>":
        if len(data) >= 24 and struct.unpack(order + "I", head)[0] in (0xA1B2C3D4, 0xA1B23C4D):      # pcap
            return [(16, order)] if struct.unpack_from(order + "I", data, 16)[0] == 0 else []
    found, position, order = [], 0, "<"
    while position + 20 <= len(data):
        if bytes(data[position:position + 4]) == b"\x0a\x0d\x0d\x0a":
            order = "<" if bytes(data[position + 8:position + 12]) == b"\x4d\x3c\x2b\x1a" else ">"
        kind, length = struct.unpack_from(order + "II", data, position)
        if length < 12 or length % 4:
            break
        if kind == 1 and struct.unpack_from(order + "I", data, position + 12)[0] == 0:
            found.append((position + 12, order))
        elif kind in (3, 6):            # the interfaces come before the packets
            break
        position += length
    return found


def repair(source, target) -> int:
    """Copy a capture with its zero packet size limits set to 262144. The source is not changed.
    Returns how many were set."""
    source, target = Path(source).expanduser(), Path(target).expanduser()
    with open(source, "rb") as f:
        places = zero_snaplen(f.read(1 << 16))
    shutil.copyfile(source, target)
    with open(target, "r+b") as f:
        for place, order in places:
            f.seek(place)
            f.write(struct.pack(order + "I", SNAPLEN))
    return len(places)


def bc_time_ns(bc_mhz: float) -> tuple[float, float]:
    """Length of a bunch crossing and of a BCID turn in ns, with the special cases of convertFile -bc."""
    if 44.4 <= bc_mhz <= 44.5:
        return 22.5, 4096 * 22.5
    if 44.0 <= bc_mhz <= 44.1:
        return 22.7137219, 4096 * 22.7137219
    return 1000 / bc_mhz, 4096 * 25.0


@dataclass
class Capture:
    path: Path
    channel: np.ndarray         # fec * 1024 + vmm * 64 + channel
    adc: np.ndarray
    tdc: np.ndarray
    bcid: np.ndarray
    over_threshold: np.ndarray
    offset: np.ndarray          # -1 to 15, -999 for a hit that convertFile skips
    marker: np.ndarray          # in clock cycles, 0 before the first marker of the VMM
    frames: int = 0
    lost_frames: int = 0
    other_packets: int = 0
    truncated: bool = False     # the file has more hits than were read
    zero_snaplen: bool = False  # needs a corrected copy for convertFile, see repair()
    notes: list[str] = field(default_factory=list)

    @property
    def n_hits(self) -> int:
        return len(self.channel)

    @property
    def good(self) -> np.ndarray:
        """Hits that convertFile uses (Clusterer::AnalyzeHits), apart from the mapping."""
        return ((self.offset > -999) & ~((self.tdc == 0) & (self.adc == 0))
                & ~((self.over_threshold == 1) & (self.adc < 16)))

    def time_ns(self, bc_mhz: float = 44.4444, tac_ns: float = 60.0) -> np.ndarray:
        bc, turn = bc_time_ns(bc_mhz)
        return (self.marker * bc + self.offset * turn
                + self.bcid * bc + 1.5 * bc - self.tdc * (tac_ns / 255))

    def counts(self) -> np.ndarray:
        """Good hits of every channel, N_CHANNELS long."""
        return np.bincount(self.channel[self.good], minlength=N_CHANNELS)

    def vmms(self) -> list[dict]:
        """The VMMs with data: [{"fec", "vmm", "hits", "channels": [64 counts]}]."""
        per_vmm = self.counts().reshape(-1, N_CH)
        return [{"fec": int(i // N_VMM), "vmm": int(i % N_VMM), "hits": int(per_vmm[i].sum()),
                 "channels": per_vmm[i].tolist()} for i in np.flatnonzero(per_vmm.sum(axis=1))]


def read_capture(path, max_hits: int | None = MAX_HITS) -> Capture:
    """Read up to about max_hits hits (None: all)."""
    path = Path(path).expanduser()
    try:
        if path.stat().st_size < 24:
            raise CaptureError(f"{path.name} is empty")
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return _read(path, data, max_hits)
    except OSError as exc:
        raise CaptureError(f"Cannot read {path}: {exc.strerror}") from None


def _read(path: Path, data, max_hits) -> Capture:
    parts, fecs, sizes = [], [], []
    frames = lost = n_records = maxiroc = 0
    reasons = Counter()
    last_counter: dict[int, int] = {}
    truncated = False
    for link, start, stop in _packets(data):
        # about 1 in 30 records is a marker, so this is slightly fewer hits than records
        if max_hits is not None and n_records >= max_hits:
            truncated = True
            break
        begin = _udp_payload(data, link, start, stop)
        if begin is None:
            reasons["not UDP over Ethernet"] += 1
            continue
        begin, stop = begin
        size = stop - begin
        if size >= 4 and struct.unpack_from(">I", data, begin)[0] == END_OF_FRAME:
            continue
        if size < _FRAME_HEADER:
            reasons["too short"] += 1
            continue
        counter, word = struct.unpack_from(">II", data, begin)
        if word >> 8 == ID_NO_DATA:
            continue
        if word >> 8 != ID_DATA:
            if data[begin:stop].find(_MAXIROC, 0, 32) >= 0:
                maxiroc += 1
            reasons["not VMM3a data"] += 1
            continue
        fec = (word >> 4) & 0xF
        n = (size - _FRAME_HEADER) // _RECORD_SIZE
        if fec == 0 or n == 0:
            reasons["FEC ID 0 or no records"] += 1
            continue
        frames += 1
        if fec in last_counter:
            step = (counter - last_counter[fec]) & 0xFFFFFFFF
            if 1 < step < 0x80000000:       # a step backwards is a FEC restart, not a loss
                lost += step - 1
        last_counter[fec] = counter
        parts.append(data[begin + _FRAME_HEADER:begin + _FRAME_HEADER + n * _RECORD_SIZE])
        fecs.append(fec)
        sizes.append(n)
        n_records += n

    if not frames:
        if maxiroc:
            raise CaptureError(f"{path.name} has MAXI-ROC data; only SRS data can be previewed")
        raise CaptureError(f"{path.name} has no VMM3a/SRS data")

    capture = _decode(path, b"".join(parts), np.repeat(np.array(fecs), sizes))
    capture.frames, capture.lost_frames, capture.truncated = frames, lost, truncated
    capture.other_packets = sum(reasons.values())
    capture.zero_snaplen = bool(zero_snaplen(data[:1 << 16]))
    if capture.zero_snaplen:
        capture.notes.insert(0, f"{path.name} was {ZERO_SNAPLEN}")
    capture.notes += [f"{n} packet(s) skipped: {reason}" for reason, n in reasons.items()]
    return capture


def _decode(path: Path, raw: bytes, fec: np.ndarray) -> Capture:
    records = np.frombuffer(raw, dtype=_RECORD)
    d1, d2 = records["d1"].astype(np.int64), records["d2"].astype(np.int64)
    is_hit = d2 >> 15 == 1
    vmm = np.where(is_hit, (d1 >> 22) & 0x1F, (d2 >> 10) & 0x1F)
    notes = []
    strange = is_hit & (vmm >= N_VMM)
    if strange.any():
        notes.append(f"{strange.sum()} hit(s) ignored: VMM number above 15")

    # the last marker of the same VMM: order the records by VMM, then carry the markers forward
    key = fec * 32 + vmm
    order = np.argsort(key, kind="stable")
    is_marker = ~is_hit[order]
    index = np.where(is_marker, np.arange(len(order)), -1)
    first = np.searchsorted(key[order], key[order])         # start of the records of this VMM
    last = np.maximum.accumulate(index)
    value = ((d1 << 10) + (d2 & 0x3FF))[order]
    marker = np.empty(len(order), np.int64)
    marker[order] = np.where(last >= first, value[last], 0)

    keep = is_hit & (vmm < N_VMM)
    d1, d2 = d1[keep], d2[keep]
    raw_offset = d1 >> 27
    offset = np.where(raw_offset <= 15, raw_offset, np.where(raw_offset == 16, -999, -1))
    marker = marker[keep]
    if len(marker) and (missing := np.count_nonzero(marker == 0)):
        notes.append(f"{missing} hit(s) before the first time marker of their VMM have no valid time")
    return Capture(path, (fec * N_VMM + vmm)[keep] * N_CH + ((d2 >> 8) & 0x3F), (d1 >> 12) & 0x3FF, d2 & 0xFF,
                   GRAY_DECODE[d1 & 0xFFF].astype(np.int64), (d2 >> 14) & 1, offset, marker, notes=notes)


# ── pcap files ───────────────────────────────────────────────────────────────

def _packets(data):
    """(link type, start, stop) of every packet. tcpdump writes the older pcap format, whatever the
    name of the file; libpcap, and so convertFile, reads both."""
    magic = data[:4]
    if magic == b"\x0a\x0d\x0d\x0a":
        yield from _pcapng(data)
        return
    for order in "<>":
        if struct.unpack(order + "I", magic)[0] in (0xA1B2C3D4, 0xA1B23C4D):
            link = struct.unpack_from(order + "I", data, 20)[0] & 0xFFFF
            position = 24
            while position + 16 <= len(data):
                length = struct.unpack_from(order + "I", data, position + 8)[0]
                position += 16
                if position + length > len(data):
                    return
                yield link, position, position + length
                position += length
            return
    raise CaptureError("This is not a pcapng or pcap file")


def _pcapng(data):
    position, order, links = 0, "<", []
    while position + 12 <= len(data):
        if data[position:position + 4] == b"\x0a\x0d\x0d\x0a":          # new section
            order = "<" if data[position + 8:position + 12] == b"\x4d\x3c\x2b\x1a" else ">"
            links = []
        kind, length = struct.unpack_from(order + "II", data, position)
        if length < 12 or length % 4 or position + length > len(data):
            return                                  # cut off, e.g. while the file is still written
        if kind == 1:
            links.append(struct.unpack_from(order + "H", data, position + 8)[0])
        elif kind == 6 and length >= 32:
            interface = struct.unpack_from(order + "I", data, position + 8)[0]
            captured = struct.unpack_from(order + "I", data, position + 20)[0]
            if interface < len(links) and captured <= length - 32:
                yield links[interface], position + 28, position + 28 + captured
        elif kind == 3 and length >= 16 and links:
            captured = min(struct.unpack_from(order + "I", data, position + 8)[0], length - 16)
            yield links[0], position + 12, position + 12 + captured
        position += length


def _udp_payload(data, link: int, start: int, stop: int):
    """(start, stop) of the payload. convertFile expects Ethernet with a plain IPv4 header."""
    if link != _ETHERNET or stop - start < 42 or data[start + 12:start + 14] != b"\x08\x00":
        return None
    if data[start + 23] != 17:
        return None
    udp = start + 14 + (data[start + 14] & 15) * 4
    if udp + 8 > stop:
        return None
    length = struct.unpack_from(">H", data, udp + 4)[0]
    return udp + 8, min(stop, udp + max(length, 8))
