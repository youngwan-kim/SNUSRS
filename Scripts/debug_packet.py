#!/usr/bin/env python3
"""
VMM3a / SRS pcapng packet viewer.

Reads a bounded chunk of UDP packets from a .pcapng (or .pcap) file,
parses the SRS VMM3a readout format and prints per-VMM hit statistics.

No external dependencies — uses only the Python standard library.

Protocol reference: vmm3a_srs.lua (ESS Wireshark plugin)
Usage:
    python3 vmm3a_viewer.py capture.pcapng
    python3 vmm3a_viewer.py capture.pcapng -n 500 --port 6006 -v
"""

from __future__ import annotations

import sys
import struct
import argparse
from collections import defaultdict

# ─────────────────────────────────────────────────────────────────────────────
# Protocol constants
# ─────────────────────────────────────────────────────────────────────────────
VMM3A_DATA_ID = 0x564D33   # ASCII "VM3"
NO_DATA_ID    = 0x564133   # ASCII "VA3"
DEFAULT_PORT  = 6006
HEADER_BYTES  = 16
ITEM_BYTES    = 6
N_CHANNELS    = 64


# ─────────────────────────────────────────────────────────────────────────────
# Minimal pcapng / pcap reader  (stdlib only)
# ─────────────────────────────────────────────────────────────────────────────

class PcapNgReader:
    """Stream packets from a .pcapng file as (link_type, bytes) tuples."""

    BLOCK_SHB = 0x0A0D0D0A
    BLOCK_IDB = 0x00000001
    BLOCK_EPB = 0x00000006
    BLOCK_SPB = 0x00000003
    BLOCK_OPB = 0x00000002   # obsolete packet block

    def __init__(self, path: str) -> None:
        self.f = open(path, "rb")
        self.endian    = "<"
        self.link_types: dict[int, int] = {}
        self._bootstrap()

    def close(self) -> None:
        self.f.close()

    # ── endianness bootstrap ──────────────────────────────────────────────────

    def _bootstrap(self) -> None: 
        type_bytes = self.f.read(4)
        if len(type_bytes) < 4:
            raise ValueError("File too short to be pcapng")
        block_type = struct.unpack(">I", type_bytes)[0]
        if block_type != self.BLOCK_SHB:
            raise ValueError(f"Not a pcapng file (first block type 0x{block_type:08X})")

        len_bytes = self.f.read(4)
        bom_bytes = self.f.read(4)
        bom = struct.unpack("<I", bom_bytes)[0]
        if bom == 0x1A2B3C4D:
            self.endian = "<"
        elif bom == 0x4D3C2B1A:
            self.endian = ">"
        else:
            raise ValueError(f"Invalid pcapng byte-order magic: 0x{bom:08X}")

        block_len = struct.unpack(self.endian + "I", len_bytes)[0] 
        remaining = block_len - 12
        if remaining > 0:
            self.f.read(remaining)   # rest of SHB body + trailing len

    # ── block I/O ─────────────────────────────────────────────────────────────

    def _read_block(self) -> tuple[int | None, bytes]:
        header = self.f.read(8)
        if len(header) < 8:
            return None, b""
        block_type, block_len = struct.unpack(self.endian + "II", header)
        body_len = block_len - 12          # exclude type+len+trailing_len
        body = self.f.read(max(body_len, 0))
        self.f.read(4)                     # trailing block length
        return block_type, body

    # ── block handlers ────────────────────────────────────────────────────────

    def _handle_idb(self, body: bytes) -> None:
        if len(body) >= 2:
            link_type = struct.unpack(self.endian + "H", body[0:2])[0]
            self.link_types[len(self.link_types)] = link_type

    def _packet_from_epb(self, body: bytes) -> tuple[int, bytes] | None:
        if len(body) < 20:
            return None
        iface_id, _tshi, _tslo, cap_len, _orig_len = struct.unpack(
            self.endian + "IIIII", body[:20]
        )
        link_type = self.link_types.get(iface_id, 1)
        return link_type, body[20 : 20 + cap_len]

    def _packet_from_spb(self, body: bytes) -> tuple[int, bytes] | None:
        if len(body) < 4:
            return None
        orig_len = struct.unpack(self.endian + "I", body[:4])[0]
        link_type = self.link_types.get(0, 1)
        return link_type, body[4 : 4 + orig_len]

    def _packet_from_opb(self, body: bytes) -> tuple[int, bytes] | None:
        if len(body) < 20:
            return None
        iface_id = struct.unpack(self.endian + "H", body[0:2])[0]
        cap_len  = struct.unpack(self.endian + "I", body[12:16])[0]
        link_type = self.link_types.get(iface_id, 1)
        return link_type, body[20 : 20 + cap_len]

    # ── iteration ─────────────────────────────────────────────────────────────

    def __iter__(self):
        return self

    def __next__(self) -> tuple[int, bytes]:
        while True:
            block_type, body = self._read_block()
            if block_type is None:
                raise StopIteration
            if block_type == self.BLOCK_SHB:
                # New section — re-detect endianness from the embedded BOM
                if len(body) >= 4:
                    bom = struct.unpack("<I", body[0:4])[0]
                    self.endian = "<" if bom == 0x1A2B3C4D else ">"
                self.link_types = {}
            elif block_type == self.BLOCK_IDB:
                self._handle_idb(body)
            elif block_type == self.BLOCK_EPB:
                pkt = self._packet_from_epb(body)
                if pkt:
                    return pkt
            elif block_type == self.BLOCK_SPB:
                pkt = self._packet_from_spb(body)
                if pkt:
                    return pkt
            elif block_type == self.BLOCK_OPB:
                pkt = self._packet_from_opb(body)
                if pkt:
                    return pkt


class PcapReader:
    """Stream packets from a legacy .pcap file as (link_type, bytes) tuples."""

    MAGIC_LE_US = 0xA1B2C3D4   # little-endian, microsecond timestamps
    MAGIC_BE_US = 0xD4C3B2A1   # big-endian,    microsecond timestamps
    MAGIC_LE_NS = 0xA1B23C4D   # little-endian, nanosecond timestamps
    MAGIC_BE_NS = 0x4D3CB2A1   # big-endian,    nanosecond timestamps

    def __init__(self, path: str) -> None:
        self.f = open(path, "rb")
        hdr = self.f.read(24)
        if len(hdr) < 24:
            raise ValueError("File too short to be pcap")
        magic = struct.unpack("<I", hdr[:4])[0]
        if magic in (self.MAGIC_LE_US, self.MAGIC_LE_NS):
            self.endian = "<"
        elif magic in (self.MAGIC_BE_US, self.MAGIC_BE_NS):
            self.endian = ">"
        else:
            raise ValueError(f"Not a pcap file (magic 0x{magic:08X})")
        self.link_type = struct.unpack(self.endian + "I", hdr[20:24])[0]

    def close(self) -> None:
        self.f.close()

    def __iter__(self):
        return self

    def __next__(self) -> tuple[int, bytes]:
        hdr = self.f.read(16)
        if len(hdr) < 16:
            raise StopIteration
        _ts_sec, _ts_us, incl_len, _orig_len = struct.unpack(self.endian + "IIII", hdr)
        data = self.f.read(incl_len)
        return self.link_type, data


def open_capture(path: str) -> PcapNgReader | PcapReader:
    """Auto-detect pcapng vs pcap and return the appropriate reader."""
    for cls in (PcapNgReader, PcapReader):
        try:
            return cls(path)
        except ValueError:
            pass
    raise ValueError(f"'{path}' is neither a .pcapng nor a .pcap file")


# ─────────────────────────────────────────────────────────────────────────────
# Layer 2-4 demuxer  (Ethernet → IPv4 → UDP)
# ─────────────────────────────────────────────────────────────────────────────

def extract_udp(link_type: int, pkt: bytes, target_port: int) -> bytes | None:
    """
    Return the UDP payload bytes if the packet matches target_port,
    or None otherwise.  Handles Ethernet (1) and raw-IP (101/228) link types.
    """
    try:
        ip_offset = 0
        if link_type == 1:            # Ethernet II
            if len(pkt) < 14:
                return None
            ethertype = struct.unpack(">H", pkt[12:14])[0]
            ip_offset = 14
            # Strip 802.1Q VLAN tags
            while ethertype == 0x8100:
                if len(pkt) < ip_offset + 4:
                    return None
                ethertype = struct.unpack(">H", pkt[ip_offset + 2 : ip_offset + 4])[0]
                ip_offset += 4
            if ethertype != 0x0800:   # not IPv4
                return None
        elif link_type in (101, 228): # Raw IPv4
            ip_offset = 0
        else:
            return None               # IPv6 / other not handled

        if len(pkt) < ip_offset + 20:
            return None
        ihl   = (pkt[ip_offset] & 0x0F) * 4
        proto = pkt[ip_offset + 9]
        if proto != 17:               # not UDP
            return None

        udp_off = ip_offset + ihl
        if len(pkt) < udp_off + 8:
            return None
        src_port, dst_port, udp_len = struct.unpack(">HHH", pkt[udp_off : udp_off + 6])
        if dst_port != target_port and src_port != target_port:
            return None
        return pkt[udp_off + 8 : udp_off + udp_len]
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Gray-code decoder
# ─────────────────────────────────────────────────────────────────────────────

def gray2bin(v: int) -> int:
    """Convert Gray code to binary (mirrors gray2bin32 from the Lua plugin)."""
    v ^= v >> 16
    v ^= v >> 8
    v ^= v >> 4
    v ^= v >> 2
    v ^= v >> 1
    return v


# ─────────────────────────────────────────────────────────────────────────────
# SRS / VMM3a payload parsers
# ─────────────────────────────────────────────────────────────────────────────

def _parse_hit(d1: int, d2: int) -> dict:
    """
    Decode a hit item (flag bit = 1).

    d1 [31:27]=offset  [26:22]=vmmid  [21:12]=adc  [11:0]=bcid(Gray)
    d2 [15]=1(flag)    [14]=othr      [13:8]=chno   [7:0]=tdc
    """
    raw_ofs = (d1 >> 27) & 0x1F
    offset  = -16 if raw_ofs == 16 else (-1 if raw_ofs == 31 else raw_ofs)
    return {
        "type":   "hit",
        "vmmid":  (d1 >> 22) & 0x1F,
        "chno":   (d2 >> 8)  & 0x3F,
        "bcid":   gray2bin(d1 & 0x0FFF),
        "tdc":    d2         & 0xFF,
        "adc":    (d1 >> 12) & 0x3FF,
        "offset": offset,
        "othr":   (d2 >> 14) & 0x01,
    }


def _parse_marker(d1: int, d2: int) -> dict:
    """
    Decode a marker item (flag bit = 0).

    Three sub-types depending on triggerFlag field and vmmid value:
      - trigger_counter  (triggerFlag=0xF, vmmid>=16)
      - marker           (triggerFlag!=0xF, vmmid<16)  — SRS timestamp marker
      - trigger_ts       (triggerFlag!=0xF, vmmid>=16) — trigger timestamp
    """
    trig_flag = (d1 >> 28) & 0xF
    vmmid     = (d2 >> 10) & 0x1F

    if trig_flag == 0x0F and vmmid >= 16:
        count = (d1 & 0x3F) * 1024 + (d2 & 0x3FF)
        return {"type": "trigger_counter", "vmmid": vmmid, "count": count}

    # 42-bit SRS timestamp: top 32 bits in d1, low 10 bits in d2[9:0]
    # Equivalent to: i64_rshift(i64_ax(d1, lshift(d2,22)), 22) from Lua
    timestamp = d1 * 1024 + (d2 & 0x3FF)
    if vmmid < 16:
        return {"type": "marker",     "vmmid": vmmid, "timestamp": timestamp}
    return     {"type": "trigger_ts", "vmmid": vmmid, "timestamp": timestamp}


def parse_srs_payload(data: bytes) -> dict | None:
    """
    Parse one SRS UDP payload.

    Returns a dict with:
      frame_counter, data_id, fec_id, udp_timestamp, hits[], markers[]
    Returns None when the payload is too short for a valid SRS header.
    """
    if len(data) < HEADER_BYTES:
        return None

    fc     = struct.unpack_from(">I", data, 0)[0]
    did    = (data[4] << 16) | (data[5] << 8) | data[6]   # bytes 4-6
    fec_id = data[7] >> 4
    ts     = struct.unpack_from(">I", data, 8)[0]

    pkt: dict = {
        "frame_counter": fc,
        "data_id":       did,
        "fec_id":        fec_id,
        "udp_timestamp": ts,
        "hits":          [],
        "markers":       [],
    }

    if did != VMM3A_DATA_ID:
        return pkt

    payload = data[HEADER_BYTES:]
    for i in range(len(payload) // ITEM_BYTES):
        off  = i * ITEM_BYTES
        d1   = struct.unpack_from(">I", payload, off)[0]
        d2   = struct.unpack_from(">H", payload, off + 4)[0]
        flag = (d2 >> 15) & 1

        item = _parse_hit(d1, d2) if flag else _parse_marker(d1, d2)
        if item["type"] == "hit":
            pkt["hits"].append(item)
        else:
            pkt["markers"].append(item)

    return pkt


# ─────────────────────────────────────────────────────────────────────────────
# Statistics accumulator
# ─────────────────────────────────────────────────────────────────────────────

class Stats:
    def __init__(self) -> None:
        self.n_packets  = 0
        self.n_vmm_pkts = 0
        self.n_nodata   = 0
        self.n_unknown  = 0
        self.fec_ids:   set[int]        = set()
        self.frames:    set[int]        = set()
        self.vmm_hits:  dict[int, int]  = defaultdict(int)
        self.vmm_chans: dict[int, set]  = defaultdict(set)
        self.vmm_adc:   dict[int, list] = defaultdict(list)
        self.vmm_tdc:   dict[int, list] = defaultdict(list)
        self.vmm_chnos: dict[int, list] = defaultdict(list)
        self.n_markers  = 0
        self.n_trig_cnt = 0
        self.n_trig_ts  = 0

    def add(self, pkt: dict) -> None:
        self.n_packets += 1
        self.fec_ids.add(pkt["fec_id"])
        self.frames.add(pkt["frame_counter"])

        did = pkt["data_id"]
        if did == VMM3A_DATA_ID:
            self.n_vmm_pkts += 1
        elif did == NO_DATA_ID:
            self.n_nodata += 1
        else:
            self.n_unknown += 1

        for h in pkt["hits"]:
            v = h["vmmid"]
            self.vmm_hits[v]  += 1
            self.vmm_chans[v].add(h["chno"])
            self.vmm_adc[v].append(h["adc"])
            self.vmm_tdc[v].append(h["tdc"])
            self.vmm_chnos[v].append(h["chno"])

        for m in pkt["markers"]:
            t = m["type"]
            if t == "marker":
                self.n_markers += 1
            elif t == "trigger_counter":
                self.n_trig_cnt += 1
            elif t == "trigger_ts":
                self.n_trig_ts += 1

    # ── report ────────────────────────────────────────────────────────────────

    def print_report(self, threshold: int | None = None) -> None:
        W = 78
        def banner(title: str) -> None:
            print("=" * W)
            print(f"  {title}")
            print("=" * W)
        def sep() -> None:
            print("─" * W)

        banner("VMM3a / SRS  Packet Statistics")
        print(f"  UDP packets read    : {self.n_packets}")
        print(f"  VMM3a data packets  : {self.n_vmm_pkts}")
        print(f"  No-data packets     : {self.n_nodata}")
        print(f"  Unknown data-ID     : {self.n_unknown}")
        print(f"  Unique frame IDs    : {len(self.frames)}")
        if self.frames:
            mn, mx = min(self.frames), max(self.frames)
            print(f"  Frame range         : {mn} … {mx}  (span {mx - mn})")
        print(f"  FEC IDs seen        : {sorted(self.fec_ids)}")
        total_hits = sum(self.vmm_hits.values())
        print(f"  Total hits          : {total_hits}")
        print(f"  Total markers       : {self.n_markers}")
        print(f"  Trigger counters    : {self.n_trig_cnt}")
        print(f"  Trigger timestamps  : {self.n_trig_ts}")
        print(f"  Active VMMs ({len(self.vmm_chans):2d})    : {sorted(self.vmm_chans)}")
        sep()

        if not self.vmm_chans:
            print("  (no hits found in this chunk)")
            print("=" * W)
            return

        # ── per-VMM table ─────────────────────────────────────────────────────
        print(
            f"  {'VMM':>4}  {'Hits':>7}  {'NCh':>4}  {'ADCavg':>7}  "
            f"{'TDCavg':>7}  Channel map  (·=empty  X=hit, 8-ch groups)"
        )
        sep()
        ruler = "|" + "|".join(f"{i:<7d}" for i in range(0, N_CHANNELS, 8)) + "|"
        print(f"  {'':4}  {'':7}  {'':4}  {'':7}  {'':7}  {ruler}")
        sep()

        for vmm in sorted(self.vmm_chans):
            chs     = self.vmm_chans[vmm]
            hits    = self.vmm_hits[vmm]
            adcs    = self.vmm_adc[vmm]
            tdcs    = self.vmm_tdc[vmm]
            adc_avg = sum(adcs) / len(adcs)
            tdc_avg = sum(tdcs) / len(tdcs)

            raw_bmap = "".join("X" if c in chs else "·" for c in range(N_CHANNELS))
            bmap_str = " ".join(raw_bmap[i : i + 8] for i in range(0, N_CHANNELS, 8))

            print(
                f"  {vmm:>4}  {hits:>7}  {len(chs):>4}  "
                f"{adc_avg:>7.1f}  {tdc_avg:>7.1f}  {bmap_str}"
            )

        sep()
        print()
        print("  Active channels per VMM (compressed ranges):")
        sep()
        for vmm in sorted(self.vmm_chans):
            chs    = sorted(self.vmm_chans[vmm])
            ch_str = _format_ranges(chs)
            print(f"  VMM {vmm:2d}  [{len(chs):2d} ch]  {ch_str}")

        print("=" * W)

        if threshold is not None:
            self._print_threshold_section(threshold, W)

    def _print_threshold_section(self, threshold: int, W: int = 78) -> None:
        def sep() -> None:
            print("─" * W)

        # Build filtered stats from raw per-hit data
        filtered_hits:  dict[int, int]  = defaultdict(int)
        filtered_chans: dict[int, set]  = defaultdict(set)
        filtered_adc:   dict[int, list] = defaultdict(list)
        filtered_tdc:   dict[int, list] = defaultdict(list)

        for vmm in self.vmm_hits:
            for chno, adc, tdc in zip(self.vmm_chnos[vmm], self.vmm_adc[vmm], self.vmm_tdc[vmm]):
                if adc >= threshold:
                    filtered_hits[vmm]  += 1
                    filtered_chans[vmm].add(chno)
                    filtered_adc[vmm].append(adc)
                    filtered_tdc[vmm].append(tdc)

        total_all  = sum(self.vmm_hits.values())
        total_over = sum(filtered_hits.values())
        pct = 100.0 * total_over / total_all if total_all else 0.0

        print()
        print("=" * W)
        print(f"  Hits over ADC threshold  (ADC ≥ {threshold})")
        print("=" * W)
        print(f"  ADC threshold       : {threshold}")
        print(f"  Hits over threshold : {total_over}  ({pct:.1f}% of total hits)")
        print(f"  Active VMMs ({len(filtered_chans):2d})    : {sorted(filtered_chans)}")
        sep()

        if not filtered_chans:
            print("  (no hits above threshold)")
            print("=" * W)
            return

        print(
            f"  {'VMM':>4}  {'Hits':>7}  {'NCh':>4}  {'ADCavg':>7}  "
            f"{'TDCavg':>7}  Channel map  (·=empty  X=hit, 8-ch groups)"
        )
        sep()
        ruler = "|" + "|".join(f"{i:<7d}" for i in range(0, N_CHANNELS, 8)) + "|"
        print(f"  {'':4}  {'':7}  {'':4}  {'':7}  {'':7}  {ruler}")
        sep()

        for vmm in sorted(filtered_chans):
            chs     = filtered_chans[vmm]
            hits    = filtered_hits[vmm]
            adcs    = filtered_adc[vmm]
            tdcs    = filtered_tdc[vmm]
            adc_avg = sum(adcs) / len(adcs)
            tdc_avg = sum(tdcs) / len(tdcs)

            raw_bmap = "".join("X" if c in chs else "·" for c in range(N_CHANNELS))
            bmap_str = " ".join(raw_bmap[i : i + 8] for i in range(0, N_CHANNELS, 8))

            print(
                f"  {vmm:>4}  {hits:>7}  {len(chs):>4}  "
                f"{adc_avg:>7.1f}  {tdc_avg:>7.1f}  {bmap_str}"
            )

        sep()
        print()
        print("  Active channels per VMM (compressed ranges):")
        sep()
        for vmm in sorted(filtered_chans):
            chs    = sorted(filtered_chans[vmm])
            ch_str = _format_ranges(chs)
            print(f"  VMM {vmm:2d}  [{len(chs):2d} ch]  {ch_str}")

        print("=" * W)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _format_ranges(nums: list[int]) -> str:
    """Compress a sorted int list into '0-3, 5, 7-9' range notation."""
    if not nums:
        return "(none)"
    ranges: list[str] = []
    start = end = nums[0]
    for n in nums[1:]:
        if n == end + 1:
            end = n
        else:
            ranges.append(f"{start}-{end}" if end != start else str(start))
            start = end = n
    ranges.append(f"{start}-{end}" if end != start else str(start))
    return ", ".join(ranges)


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="vmm3a_viewer",
        description=(
            "Parse SRS/VMM3a UDP packets from a .pcapng (or .pcap) file\n"
            "and display per-VMM hit statistics."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("pcapng_file",
                    help="Input capture file (.pcapng or .pcap)")
    ap.add_argument("-n", "--max-packets", type=int, default=1000,
                    metavar="N",
                    help="Stop after N matching VMM UDP packets (default: 1000)")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT,
                    help=f"UDP port to filter on (default: {DEFAULT_PORT})")
    ap.add_argument("-v", "--verbose", action="store_true",
                    help="Print one summary line per parsed packet")
    ap.add_argument("-t", "--threshold", type=int, default=None,
                    metavar="ADC",
                    help="Also show stats for hits with ADC ≥ ADC (0–1023)")
    return ap


def main() -> None:
    args = build_parser().parse_args()

    print(
        f"Opening '{args.pcapng_file}'  "
        f"(chunk ≤ {args.max_packets} VMM packets, UDP port {args.port}) …\n"
    )

    try:
        reader = open_capture(args.pcapng_file)
    except FileNotFoundError:
        sys.exit(f"Error: file not found: {args.pcapng_file}")
    except ValueError as e:
        sys.exit(f"Error: {e}")

    stats   = Stats()
    n_read  = 0
    n_skip  = 0

    try:
        for link_type, raw_pkt in reader:
            if n_read >= args.max_packets:
                break
            payload = extract_udp(link_type, raw_pkt, args.port)
            if payload is None:
                n_skip += 1
                continue

            pkt = parse_srs_payload(payload)
            if pkt is None:
                n_skip += 1
                continue

            stats.add(pkt)
            n_read += 1

            if args.verbose:
                did_label = {VMM3A_DATA_ID: "VMM3a", NO_DATA_ID: "NoData"}.get(
                    pkt["data_id"], f"0x{pkt['data_id']:06X}"
                )
                print(
                    f"  fc={pkt['frame_counter']:10d}  fec={pkt['fec_id']}  "
                    f"type={did_label:<7}  hits={len(pkt['hits']):4d}  "
                    f"markers={len(pkt['markers']):3d}"
                )
    except KeyboardInterrupt:
        print("\n[interrupted — printing partial statistics]\n")
    finally:
        reader.close()

    if args.verbose:
        print()

    print(f"Packets matched: {n_read}  |  non-VMM skipped: {n_skip}\n")
    stats.print_report(threshold=args.threshold)


if __name__ == "__main__":
    main()
