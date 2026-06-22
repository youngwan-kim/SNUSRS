"""
Live SRS UDP packet monitor.
Sniffs the data interface, decodes SRS VMM3a packets, accumulates rolling histograms.
Packet format verified against CalibrationModule::Parse_VMM3_SRS in vmmsc source.
"""
import socket
import struct
import threading
import time
import logging
import collections
import numpy as np

log = logging.getLogger(__name__)

# SRS data packet constants
SRS_DATA_ID    = 0x564d33  # top 3 bytes of the 4-byte data_id field
SRS_HEADER_LEN = 16        # frame_counter(4) + data_id(4) + udp_ts(4) + overflow(4)
SRS_HIT_LEN    = 6         # data1(4) + data2(2) per hit record
DATA_PORT      = 6006

RATE_WINDOW = 60  # seconds for rolling hit-rate window

# Gray-to-binary lookup table for 12-bit BCID decoding.
# GRAY_DECODE[gray_code] = binary_value
# Reference: CalibrationModule::Gray2bin32
GRAY_DECODE = [0] * 4096
for _g in range(4096):
    _b = _g
    _mask = _b >> 1
    while _mask:
        _b ^= _mask
        _mask >>= 1
    GRAY_DECODE[_g] = _b


def _decode_hit(data1: int, data2: int) -> dict | None:
    """
    Decode a 6-byte SRS hit record.
    data2 bit layout (MSB first):
      [15]    dataflag  — 1 = data hit, 0 = marker/trigger (discard)
      [14]    OT        — over-threshold flag
      [13:8]  channel   — strip/channel number (6 bits)
      [7:0]   TDC       — fine timing (8 bits)
    data1 bit layout:
      [31:27] triggerOffset (5 bits, signed)
      [26:22] vmmId     (5 bits)
      [21:12] ADC       (10 bits)
      [11:0]  BCID      (12 bits, Gray-coded)
    """
    dataflag = (data2 >> 15) & 0x1
    if not dataflag:
        return None   # marker or trigger word — not a hit

    ot      = (data2 >> 14) & 0x1
    channel = (data2 >>  8) & 0x3F
    tdc     = (data2 >>  0) & 0xFF

    offset  = (data1 >> 27) & 0x1F
    if offset >= 16:
        offset -= 32
    vmm_id  = (data1 >> 22) & 0x1F
    adc     = (data1 >> 12) & 0x3FF
    bcid_g  = (data1 >>  0) & 0xFFF
    bcid    = GRAY_DECODE[bcid_g]

    return {
        "channel": channel,
        "vmm":     vmm_id,
        "adc":     adc,
        "bcid":    bcid,
        "tdc":     tdc,
        "ot":      ot,
        "offset":  offset,
    }


class HistogramAccumulator:
    """Thread-safe rolling histograms for the live dashboard."""

    def __init__(self, n_vmm: int = 16, n_ch: int = 64):
        self.n_vmm = n_vmm
        self.n_ch  = n_ch
        self._lock = threading.Lock()
        self.reset()

    def reset(self):
        with self._lock if hasattr(self, "_lock") else _null_ctx():
            self.adc_counts   = np.zeros(1024, dtype=np.int64)
            self.ch_occ       = np.zeros((self.n_vmm, self.n_ch), dtype=np.int64)
            self.ot_counts    = np.zeros(self.n_vmm, dtype=np.int64)
            self.adc_per_vmm  = np.zeros((self.n_vmm, 1024), dtype=np.int64)
            # ch_adc_2d[vmm][adc_bin][channel] — 64 adc bins (16 counts/bin)
            self.ch_adc_2d    = np.zeros((self.n_vmm, 64, self.n_ch), dtype=np.int64)
            # bcid_per_vmm: 128 bins (12-bit BCID, 32 counts/bin)
            self.bcid_per_vmm = np.zeros((self.n_vmm, 128), dtype=np.int64)
            # tdc_per_vmm: full 256-bin TDC histogram (8-bit)
            self.tdc_per_vmm  = np.zeros((self.n_vmm, 256), dtype=np.int64)
            self.total_hits   = 0
            self.total_frames = 0
            self._rate_times  = collections.deque()
            self.start_time   = time.time()

    def add_frame(self, hits: list[dict]):
        now = time.time()
        with self._lock:
            self.total_frames += 1
            cutoff = now - RATE_WINDOW
            for h in hits:
                self.total_hits += 1
                adc = min(h["adc"], 1023)
                self.adc_counts[adc] += 1
                vmm = h["vmm"] % self.n_vmm
                ch  = h["channel"] % self.n_ch
                self.ch_occ[vmm, ch] += 1
                if h["ot"]:
                    self.ot_counts[vmm] += 1
                self._rate_times.append(now)
                self.adc_per_vmm[vmm, adc] += 1
                adc_bin = adc >> 4   # 64 bins, 16 ADC counts each
                self.ch_adc_2d[vmm, adc_bin, ch] += 1
                self.bcid_per_vmm[vmm, h["bcid"] >> 5] += 1  # 128 bins
                self.tdc_per_vmm[vmm, h["tdc"]] += 1
            while self._rate_times and self._rate_times[0] < cutoff:
                self._rate_times.popleft()

    def snapshot(self) -> dict:
        now = time.time()
        with self._lock:
            elapsed = max(now - self.start_time, 1e-3)
            rate = len(self._rate_times) / min(elapsed, RATE_WINDOW)
            # Only include VMMs that have recorded at least one hit
            active = [v for v in range(self.n_vmm)
                      if self.adc_per_vmm[v].sum() > 0]
            return {
                "running":      True,
                "total_hits":   int(self.total_hits),
                "total_frames": int(self.total_frames),
                "hit_rate_hz":  round(rate, 1),
                "elapsed_s":    round(elapsed, 1),
                "adc":          self.adc_counts.tolist(),
                "ch_occ":       self.ch_occ.tolist(),
                "ot_per_vmm":   self.ot_counts.tolist(),
                # per-VMM spectra (only active VMMs)
                "adc_per_vmm":  {str(v): self.adc_per_vmm[v].tolist() for v in active},
                "ch_adc_2d":    {str(v): self.ch_adc_2d[v].tolist() for v in active},
                "bcid_per_vmm": {str(v): self.bcid_per_vmm[v].tolist() for v in active},
                "tdc_per_vmm":  {str(v): self.tdc_per_vmm[v].tolist() for v in active},
            }


class _null_ctx:
    def __enter__(self): return self
    def __exit__(self, *a): pass


class AcqMonitor:
    """Sniffs UDP traffic on DATA_PORT and feeds the histogram accumulator."""

    def __init__(self):
        self._thread: threading.Thread | None = None
        self._stop_evt = threading.Event()
        self.hist = HistogramAccumulator()
        # Debug counters (updated by the listener thread, read by endpoints)
        self._dbg_lock         = threading.Lock()
        self._pkts_received    = 0
        self._pkts_id_ok       = 0
        self._pkts_id_mismatch = 0
        self._records_total    = 0
        self._records_hits     = 0
        self._records_markers  = 0
        self._last_pkt_size    = 0
        self._last_data_id_hex = "—"
        self._last_hit_sample  = None   # last decoded hit dict
        # pcapng WebSocket subscriber state
        self._pcap_lock   = threading.Lock()
        self._pcap_clients: set = set()         # asyncio.Queue instances
        self._pcap_loop   = None                # asyncio event loop

    def start(self, config: dict):
        if self._thread and self._thread.is_alive():
            return
        self._stop_evt.clear()
        self.hist.reset()
        with self._dbg_lock:
            self._pkts_received = self._pkts_id_ok = self._pkts_id_mismatch = 0
            self._records_total = self._records_hits = self._records_markers = 0
            self._last_pkt_size = 0
            self._last_data_id_hex = "—"
            self._last_hit_sample = None
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        log.info("AcqMonitor started on UDP port %d", DATA_PORT)

    def stop(self):
        self._stop_evt.set()
        if self._thread:
            self._thread.join(timeout=3)
        log.info("AcqMonitor stopped — pkts=%d id_ok=%d hits=%d markers=%d",
                 self._pkts_received, self._pkts_id_ok,
                 self._records_hits, self._records_markers)

    def register_pcap_client(self, queue, loop) -> None:
        with self._pcap_lock:
            self._pcap_clients.add(queue)
            self._pcap_loop = loop

    def unregister_pcap_client(self, queue) -> None:
        with self._pcap_lock:
            self._pcap_clients.discard(queue)

    def snapshot(self) -> dict:
        if not (self._thread and self._thread.is_alive()):
            return {"running": False, "total_hits": 0, "total_frames": 0,
                    "hit_rate_hz": 0, "elapsed_s": 0,
                    "adc": [], "ch_occ": [], "ot_per_vmm": []}
        return self.hist.snapshot()

    def debug_snapshot(self) -> dict:
        with self._dbg_lock:
            return {
                "running":           bool(self._thread and self._thread.is_alive()),
                "pkts_received":     self._pkts_received,
                "pkts_id_ok":        self._pkts_id_ok,
                "pkts_id_mismatch":  self._pkts_id_mismatch,
                "records_total":     self._records_total,
                "records_hits":      self._records_hits,
                "records_markers":   self._records_markers,
                "last_pkt_size":     self._last_pkt_size,
                "last_data_id_hex":  self._last_data_id_hex,
                "last_hit":          self._last_hit_sample,
            }

    def _run(self):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except AttributeError:
                pass
            sock.bind(("", DATA_PORT))
            sock.settimeout(0.5)
            log.info("Listening for SRS data on UDP port %d", DATA_PORT)

            while not self._stop_evt.is_set():
                try:
                    data, addr = sock.recvfrom(65535)
                except socket.timeout:
                    continue
                self._process_packet(data)
        except Exception:
            log.exception("AcqMonitor error")
        finally:
            try:
                sock.close()
            except Exception:
                pass

    def _process_packet(self, data: bytes):
        with self._dbg_lock:
            self._pkts_received += 1
            self._last_pkt_size = len(data)

        if len(data) < SRS_HEADER_LEN:
            return

        frame_counter = struct.unpack_from(">I", data, 0)[0]
        raw_id_word   = struct.unpack_from(">I", data, 4)[0]
        data_id       = raw_id_word >> 8   # top 3 bytes

        with self._dbg_lock:
            self._last_data_id_hex = hex(raw_id_word)

        if data_id != SRS_DATA_ID:
            with self._dbg_lock:
                self._pkts_id_mismatch += 1
            log.debug("Unknown data_id %s (expected 0x%x), pkt %dB",
                      hex(raw_id_word), SRS_DATA_ID, len(data))
            return

        with self._dbg_lock:
            self._pkts_id_ok += 1

        hits = []
        offset = SRS_HEADER_LEN
        n_records = 0
        n_markers = 0

        while offset + SRS_HIT_LEN <= len(data):
            d1 = struct.unpack_from(">I", data, offset)[0]
            d2 = struct.unpack_from(">H", data, offset + 4)[0]
            hit = _decode_hit(d1, d2)
            if hit is not None:
                hits.append(hit)
            else:
                n_markers += 1
            n_records += 1
            offset += SRS_HIT_LEN

        with self._dbg_lock:
            self._records_total   += n_records
            self._records_hits    += len(hits)
            self._records_markers += n_markers
            if hits:
                self._last_hit_sample = hits[-1]

        if hits:
            self.hist.add_frame(hits)
        elif n_records > 0:
            # Frame with only markers (trigger records, no actual hits) — still count it
            self.hist.add_frame([])

        # Forward raw packet to any pcapng WebSocket subscribers
        with self._pcap_lock:
            if self._pcap_clients and self._pcap_loop:
                ts_us = int(time.time() * 1_000_000)
                payload = (ts_us, bytes(data))
                for q in list(self._pcap_clients):
                    try:
                        self._pcap_loop.call_soon_threadsafe(q.put_nowait, payload)
                    except Exception:
                        pass


# Application-global monitor
_monitor: AcqMonitor | None = None


def get_monitor() -> AcqMonitor:
    global _monitor
    if _monitor is None:
        _monitor = AcqMonitor()
    return _monitor
