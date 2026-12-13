"""Live monitor: receives SRS data frames on UDP and accumulates histograms per FEC and VMM."""
import logging
import socket
import threading
import time
from collections import deque

import numpy as np

from acquisition.decoder import NotSRSData, decode_frame
from core.settings import settings

log = logging.getLogger(__name__)

N_VMM = 16              # VMMs per FEC
N_CH = 64
RATE_WINDOW = 5         # seconds averaged for the displayed hit rate
RECEIVE_BUFFER = 32 * 1024 * 1024


def vmm_key(fec_id: int, vmm: int) -> str:
    """Identifier used in snapshots, e.g. "2.5" for FEC 2, VMM 5 (hybrid 2, chip 1)."""
    return f"{fec_id}.{vmm}"


class FecHistograms:
    """Counts of one FEC. The FEC ID is the one in the data, i.e. the last IP octet modulo 16."""

    def __init__(self):
        self.adc = np.zeros((N_VMM, 1024), np.int64)
        self.bcid = np.zeros((N_VMM, 128), np.int64)            # 32 counts per bin
        self.tdc = np.zeros((N_VMM, 256), np.int64)
        self.channel_adc = np.zeros((N_VMM, 64, N_CH), np.int64)  # 16 ADC counts per bin
        self.over_threshold = np.zeros(N_VMM, np.int64)
        self.frames = 0
        self.lost_frames = 0
        self._last_counter: int | None = None

    def new_sequence(self):
        self._last_counter = None

    def count_frame(self, counter: int):
        self.frames += 1
        if self._last_counter is not None:
            step = (counter - self._last_counter) & 0xFFFFFFFF
            if 1 < step < 0x80000000:       # a step backwards is a FEC restart, not a loss
                self.lost_frames += step - 1
        self._last_counter = counter

    def add(self, frame):
        vmm = frame.vmm % N_VMM

        def fill(hist, *index):
            flat = np.ravel_multi_index((vmm, *index), hist.shape)
            hist += np.bincount(flat, minlength=hist.size).reshape(hist.shape)

        fill(self.adc, frame.adc)
        fill(self.bcid, frame.bcid >> 5)
        fill(self.tdc, frame.tdc)
        fill(self.channel_adc, frame.adc >> 4, frame.channel)
        self.over_threshold += np.bincount(vmm, weights=frame.over_threshold,
                                           minlength=N_VMM).astype(np.int64)


class Histograms:
    """Thread-safe collection of histograms for all FECs."""

    def __init__(self):
        self._lock = threading.Lock()
        self.reset()

    def reset(self):
        with self._lock:
            self._fecs: dict[int, FecHistograms] = {}
            self._senders: dict[str, dict] = {}     # IP → {"frames", "ids": FEC IDs in its data}
            self._recent: deque[list] = deque()     # [second, hits]
            self.total_hits = 0
            self.start_time = time.time()
            self.stop_time: float | None = None

    def resume(self):
        """Continue filling after a pause. A jump of the frame counter in between is not a loss."""
        with self._lock:
            for fec in self._fecs.values():
                fec.new_sequence()
            self._recent.clear()
            self.start_time = time.time()
            self.stop_time = None

    def freeze(self):
        """Stop the clock when data taking ends; the histograms stay available."""
        with self._lock:
            self.stop_time = time.time()

    def add(self, frame, sender: str | None = None):
        now = int(time.time())
        with self._lock:
            if sender is not None:
                source = self._senders.setdefault(sender, {"frames": 0, "ids": set()})
                source["frames"] += 1
                source["ids"].add(frame.fec_id)
            fec = self._fecs.setdefault(frame.fec_id, FecHistograms())
            fec.count_frame(frame.counter)
            if frame.n_hits:
                fec.add(frame)
            self.total_hits += frame.n_hits
            if self._recent and self._recent[-1][0] == now:
                self._recent[-1][1] += frame.n_hits
            else:
                self._recent.append([now, frame.n_hits])
            while self._recent[0][0] <= now - RATE_WINDOW - 1:
                self._recent.popleft()

    def _rate(self) -> float:
        if self.stop_time is not None:
            return 0.0
        now = time.time()
        # whole seconds only, so the current partial second does not pull the rate down
        hits = sum(n for second, n in self._recent if now - RATE_WINDOW - 1 < second <= now - 1)
        return hits / min(RATE_WINDOW, max(now - self.start_time, 1.0))

    def summary(self) -> dict:
        with self._lock:
            return {
                "total_hits": self.total_hits,
                "total_frames": sum(f.frames for f in self._fecs.values()),
                "lost_frames": sum(f.lost_frames for f in self._fecs.values()),
                "hit_rate_hz": round(self._rate(), 1),
                "elapsed_s": round((self.stop_time or time.time()) - self.start_time, 1),
            }

    def per_sender(self) -> dict[str, dict]:
        """Frames, lost frames and hits per sender IP, i.e. per FEC."""
        with self._lock:
            return {ip: {"frames": s["frames"],
                         "lost_frames": sum(self._fecs[i].lost_frames for i in s["ids"]),
                         "hits": int(sum(self._fecs[i].adc.sum() for i in s["ids"]))}
                    for ip, s in self._senders.items()}

    def snapshot(self) -> dict:
        result = self.summary()
        with self._lock:
            active = [(vmm_key(fec_id, v), f, v)
                      for fec_id, f in sorted(self._fecs.items())
                      for v in range(N_VMM) if f.adc[v].any()]
            total = sum((f.adc.sum(axis=0) for f in self._fecs.values()), np.zeros(1024, np.int64))
            result |= {
                "adc": total.tolist(),
                "channels_per_vmm": {k: f.channel_adc[v].sum(axis=0).tolist() for k, f, v in active},
                "over_threshold": {k: int(f.over_threshold[v]) for k, f, v in active},
                "adc_per_vmm": {k: f.adc[v].tolist() for k, f, v in active},
                "ch_adc_2d": {k: f.channel_adc[v].tolist() for k, f, v in active},
                "bcid_per_vmm": {k: f.bcid[v].tolist() for k, f, v in active},
                "tdc_per_vmm": {k: f.tdc[v].tolist() for k, f, v in active},
            }
        return result


class AcqMonitor:
    """Listens on the data port in a background thread while acquisition is on."""

    def __init__(self):
        self.hist = Histograms()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        # Called with (datagram, sender) for everything received; used by the built-in recorder
        self.sink = None
        # Called with (decoded frame, sender IP); used by the calibrations
        self.frame_sink = None
        self._debug = {}
        self._reset_debug()

    def _reset_debug(self):
        self._debug = {"pkts_received": 0, "pkts_id_ok": 0, "pkts_id_mismatch": 0,
                       "records_total": 0, "records_hits": 0, "records_markers": 0,
                       "last_pkt_size": 0, "last_error": None, "last_hit": None}

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, reset: bool = True):
        """
        Start listening. Raises OSError if the port is unavailable.
        reset: clear the histograms; otherwise continue to fill them (next subrun of a run).
        """
        if self.running:
            return
        sock = self._open_socket()      # bind here, so that a failure reaches the caller
        self._stop.clear()
        self._reset_debug()
        if reset:
            self.hist.reset()
        else:
            self.hist.resume()
        self._thread = threading.Thread(target=self._run, args=(sock,), daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
            self.hist.freeze()
        self._thread = None

    @staticmethod
    def _open_socket() -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        size = RECEIVE_BUFFER
        while size >= 1 << 20:          # take the largest buffer the system allows
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, size)
                break
            except OSError:
                size //= 2
        try:
            sock.bind(("", settings.data_port))
        except OSError:
            sock.close()
            raise
        sock.settimeout(0.2)
        return sock

    def _run(self, sock: socket.socket):
        with sock:
            while not self._stop.is_set():
                try:
                    data, address = sock.recvfrom(65535)
                except TimeoutError:
                    continue
                try:
                    self._process(data, address)
                except Exception:
                    log.exception("Error while processing a data frame")

    def _process(self, data: bytes, address: tuple[str, int]):
        debug = self._debug
        debug["pkts_received"] += 1
        debug["last_pkt_size"] = len(data)
        if self.sink:
            self.sink(data, address)
        try:
            frame = decode_frame(data)
        except NotSRSData as exc:
            debug["pkts_id_mismatch"] += 1
            debug["last_error"] = str(exc)
            return
        if frame is None:
            return
        debug["pkts_id_ok"] += 1
        debug["records_total"] += frame.n_records
        debug["records_hits"] += frame.n_hits
        debug["records_markers"] += frame.n_records - frame.n_hits
        if frame.n_hits:
            debug["last_hit"] = {"fec": frame.fec_id, "vmm": int(frame.vmm[-1]),
                                 "channel": int(frame.channel[-1]), "adc": int(frame.adc[-1]),
                                 "bcid": int(frame.bcid[-1]), "tdc": int(frame.tdc[-1]),
                                 "ot": int(frame.over_threshold[-1])}
        self.hist.add(frame, address[0])
        if self.frame_sink:
            self.frame_sink(frame, address[0])

    def snapshot(self) -> dict:
        return {"running": self.running, **self.hist.snapshot()}

    def per_sender(self) -> dict[str, dict]:
        return self.hist.per_sender()

    def debug_snapshot(self) -> dict:
        return {"running": self.running, **self._debug}


_monitor = AcqMonitor()


def get_monitor() -> AcqMonitor:
    return _monitor
