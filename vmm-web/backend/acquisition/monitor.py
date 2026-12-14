"""Live monitor: receives SRS data frames on UDP and accumulates histograms per FEC and VMM."""
import json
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
RATE_HISTORY = 600      # seconds of hit rate per VMM kept for the plot
RECEIVE_BUFFER = 32 * 1024 * 1024
BATCH_HITS = 100_000    # hits collected before they are counted; reading counts them at once


def vmm_key(fec_id: int, vmm: int) -> str:
    """Identifier used in snapshots, e.g. "2.5" for FEC 2, VMM 5 (hybrid 2, chip 1)."""
    return f"{fec_id}.{vmm}"


class FecHistograms:
    """
    Counts of one FEC, per VMM and channel. The FEC ID is the one in the data, i.e. the last IP
    octet modulo 16. Spectra per VMM are sums over the channels.
    """

    def __init__(self):
        self._ch_adc = np.zeros((N_VMM, N_CH, 1024), np.int64)
        self._ch_tdc = np.zeros((N_VMM, N_CH, 256), np.int64)
        self._ch_bcid = np.zeros((N_VMM, N_CH, 128), np.int64)     # 32 counts per bin
        self._ch_over_threshold = np.zeros((N_VMM, N_CH), np.int64)
        self._pending: list[tuple] = []     # hits not yet counted
        self._n_pending = 0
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
        """
        Hits are collected and counted in batches: one bincount over the whole array costs
        about as much as counting 100,000 hits one by one.
        """
        ch = (frame.vmm.astype(np.int64) % N_VMM) * N_CH + frame.channel % N_CH
        self._pending.append((ch, frame.adc & 0x3FF, frame.tdc & 0xFF, (frame.bcid & 0xFFF) >> 5,
                              frame.over_threshold))
        self._n_pending += len(ch)
        if self._n_pending >= BATCH_HITS:
            self._count()

    def _count(self):
        if not self._pending:
            return
        ch, adc, tdc, bcid, over = (np.concatenate(parts) for parts in zip(*self._pending))
        self._pending, self._n_pending = [], 0
        for hist, bins in ((self._ch_adc, adc), (self._ch_tdc, tdc), (self._ch_bcid, bcid)):
            flat = ch * hist.shape[2] + bins
            if len(flat) * 8 < hist.size:       # few hits: count only those
                index, count = np.unique(flat, return_counts=True)
                hist.reshape(-1)[index] += count
            else:
                hist += np.bincount(flat, minlength=hist.size).reshape(hist.shape)
        self._ch_over_threshold += np.bincount(
            ch, weights=over, minlength=N_VMM * N_CH).astype(np.int64).reshape(N_VMM, N_CH)

    # ── per channel (counts everything still pending first) ─────────────────

    @property
    def ch_adc(self) -> np.ndarray:
        self._count()
        return self._ch_adc

    @property
    def ch_tdc(self) -> np.ndarray:
        self._count()
        return self._ch_tdc

    @property
    def ch_bcid(self) -> np.ndarray:
        self._count()
        return self._ch_bcid

    @property
    def ch_over_threshold(self) -> np.ndarray:
        self._count()
        return self._ch_over_threshold

    # ── per VMM ──────────────────────────────────────────────────────────────

    @property
    def hits(self) -> np.ndarray:
        """Hits per VMM and channel."""
        return self.ch_adc.sum(axis=2)

    @property
    def adc(self) -> np.ndarray:
        return self.ch_adc.sum(axis=1)

    @property
    def tdc(self) -> np.ndarray:
        return self.ch_tdc.sum(axis=1)

    @property
    def bcid(self) -> np.ndarray:
        return self.ch_bcid.sum(axis=1)

    @property
    def channel_adc(self) -> np.ndarray:
        """[vmm, ADC bin of 16 counts, channel]"""
        return self.ch_adc.reshape(N_VMM, N_CH, 64, 16).sum(axis=3).transpose(0, 2, 1)

    @property
    def over_threshold(self) -> np.ndarray:
        return self.ch_over_threshold.sum(axis=1)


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
            # [second, {FEC ID: hits per VMM}], for the rate per VMM over time
            self._per_vmm: deque[list] = deque(maxlen=RATE_HISTORY)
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
            fec = self._fecs.get(frame.fec_id)
            if fec is None:
                fec = self._fecs[frame.fec_id] = FecHistograms()
            fec.count_frame(frame.counter)
            if frame.n_hits:
                fec.add(frame)
            self.total_hits += frame.n_hits
            if frame.n_hits:
                if not self._per_vmm or self._per_vmm[-1][0] != now:
                    self._per_vmm.append([now, {}])
                second = self._per_vmm[-1][1]
                counts = np.bincount(frame.vmm % N_VMM, minlength=N_VMM)
                if frame.fec_id in second:
                    second[frame.fec_id] += counts
                else:
                    second[frame.fec_id] = counts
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
            sums = {fec_id: (f.hits, f.adc, f.channel_adc, f.bcid, f.tdc, f.over_threshold)
                    for fec_id, f in sorted(self._fecs.items())}
        active = [(vmm_key(fec_id, v), arrays, v)
                  for fec_id, arrays in sums.items() for v in range(N_VMM) if arrays[0][v].any()]
        total = sum((arrays[1].sum(axis=0) for arrays in sums.values()), np.zeros(1024, np.int64))
        result |= {
            "adc": total.tolist(),
            "channels_per_vmm": {k: a[0][v].tolist() for k, a, v in active},
            "over_threshold": {k: int(a[5][v]) for k, a, v in active},
            "adc_per_vmm": {k: a[1][v].tolist() for k, a, v in active},
            "ch_adc_2d": {k: a[2][v].tolist() for k, a, v in active},
            "bcid_per_vmm": {k: a[3][v].tolist() for k, a, v in active},
            "tdc_per_vmm": {k: a[4][v].tolist() for k, a, v in active},
            "rate_per_vmm": self.rate_per_vmm(),
        }
        return result

    # ── saving and loading ───────────────────────────────────────────────────

    def export(self) -> dict[str, np.ndarray]:
        """Copy of everything, for numpy.savez; read back with from_export."""
        with self._lock:
            arrays = {}
            for fec_id, f in self._fecs.items():
                arrays |= {f"fec{fec_id}_adc": f.ch_adc.copy(), f"fec{fec_id}_tdc": f.ch_tdc.copy(),
                           f"fec{fec_id}_bcid": f.ch_bcid.copy(), f"fec{fec_id}_over": f.ch_over_threshold.copy()}
            seconds = [second for second, _ in self._per_vmm]
            arrays["rate_t"] = np.array(seconds, np.int64)
            for fec_id in self._fecs:
                arrays[f"rate{fec_id}"] = np.array(
                    [counts.get(fec_id, np.zeros(N_VMM, np.int64)) for _, counts in self._per_vmm],
                    np.int64).reshape(len(seconds), N_VMM)
            meta = {"version": 1, "total_hits": self.total_hits, "start_time": self.start_time,
                    "stop_time": self.stop_time or time.time(),
                    "fecs": {str(i): {"frames": f.frames, "lost_frames": f.lost_frames} for i, f in self._fecs.items()},
                    "senders": {ip: {"frames": v["frames"], "ids": sorted(v["ids"])} for ip, v in self._senders.items()}}
        arrays["meta"] = np.array(json.dumps(meta))
        return arrays

    @classmethod
    def from_export(cls, arrays, base=None, start: float | None = None, stop: float | None = None) -> "Histograms":
        """
        Frozen histograms from export(). base: an earlier export of the same filling, subtracted,
        which gives the content of one subrun from the sums saved after each subrun.
        """
        meta = json.loads(str(arrays["meta"][()]))
        old = json.loads(str(base["meta"][()])) if base is not None else None
        h = cls()
        for key, values in meta["fecs"].items():
            fec_id, f = int(key), FecHistograms()
            for name, target in (("adc", f._ch_adc), ("tdc", f._ch_tdc), ("bcid", f._ch_bcid),
                                 ("over", f._ch_over_threshold)):
                target += arrays[f"fec{fec_id}_{name}"]
                if old is not None and f"fec{fec_id}_{name}" in base:
                    target -= base[f"fec{fec_id}_{name}"]
            f.frames, f.lost_frames = values["frames"], values["lost_frames"]
            if old is not None and key in old["fecs"]:
                f.frames -= old["fecs"][key]["frames"]
                f.lost_frames -= old["fecs"][key]["lost_frames"]
            h._fecs[fec_id] = f
        for ip, v in meta["senders"].items():
            frames = v["frames"] - (old["senders"].get(ip, {}).get("frames", 0) if old else 0)
            h._senders[ip] = {"frames": frames, "ids": set(v["ids"])}
        h.total_hits = meta["total_hits"] - (old["total_hits"] if old else 0)
        h.start_time = start if start is not None else old["stop_time"] if old else meta["start_time"]
        h.stop_time = stop if stop is not None else meta["stop_time"]
        seconds = arrays["rate_t"]
        for i, second in enumerate(seconds):
            if h.start_time - 1 <= second <= h.stop_time:
                h._per_vmm.append([int(second), {int(k[4:]): arrays[k][i].copy() for k in arrays
                                                 if k.startswith("rate") and k != "rate_t"}])
        return h

    def hits_per_channel(self) -> tuple[dict[int, np.ndarray], dict[str, set[int]]]:
        """Hits per FEC ID as [vmm, channel], and the FEC IDs seen from each sender IP."""
        with self._lock:
            return ({fec_id: f.hits.copy() for fec_id, f in self._fecs.items()},
                    {ip: set(s["ids"]) for ip, s in self._senders.items()})

    def rate_per_vmm(self) -> dict:
        """
        Hits per second of each VMM over the last minutes: {"t": [seconds], "hz": {key: [...]}}.
        Whole seconds only; seconds without hits count as 0 while data is being taken.
        """
        with self._lock:
            history = [(second, {k: v.copy() for k, v in counts.items()}) for second, counts in self._per_vmm]
            end = int(self.stop_time) if self.stop_time is not None else int(time.time()) - 1
        history = [(second, counts) for second, counts in history if second <= end]
        if not history:
            return {"t": [], "hz": {}}
        first = max(history[0][0], end - RATE_HISTORY + 1)
        times = list(range(first, end + 1))
        rates: dict[str, list[int]] = {}
        for second, counts in history:
            if second < first:
                continue
            for fec_id, per_vmm in counts.items():
                for vmm in np.flatnonzero(per_vmm):
                    rates.setdefault(vmm_key(fec_id, int(vmm)), [0] * len(times))[second - first] = int(per_vmm[vmm])
        return {"t": times, "hz": dict(sorted(rates.items(), key=lambda kv: tuple(map(int, kv[0].split("."))))) }

    def channel(self, fec_id: int, vmm: int, channel: int) -> dict:
        """Spectra of one channel; all zero if it has no hits."""
        with self._lock:
            f = self._fecs.get(fec_id)
            if f is None:
                adc, tdc, bcid, over = np.zeros(1024), np.zeros(256), np.zeros(128), 0
            else:
                adc, tdc = f.ch_adc[vmm, channel].copy(), f.ch_tdc[vmm, channel].copy()
                bcid, over = f.ch_bcid[vmm, channel].copy(), int(f.ch_over_threshold[vmm, channel])
        hits = int(adc.sum())

        def stats(counts, scale=1):
            if not hits:
                return None, None
            x = (np.arange(len(counts)) + (0.5 if scale > 1 else 0)) * scale
            mean = float((counts * x).sum() / hits)
            return round(mean, 1), round(float(np.sqrt(max((counts * (x - mean) ** 2).sum() / hits, 0))), 1)

        adc_mean, adc_rms = stats(adc)
        tdc_mean, tdc_rms = stats(tdc)
        return {"fec": fec_id, "vmm": vmm, "channel": channel, "hits": hits, "over_threshold": over,
                "adc_mean": adc_mean, "adc_rms": adc_rms, "tdc_mean": tdc_mean, "tdc_rms": tdc_rms,
                "adc": adc.astype(int).tolist(), "tdc": tdc.astype(int).tolist(),
                "bcid": bcid.astype(int).tolist()}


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

    def channel(self, fec_id: int, vmm: int, channel: int) -> dict:
        return self.hist.channel(fec_id, vmm, channel)

    def debug_snapshot(self) -> dict:
        return {"running": self.running, **self._debug}


_monitor = AcqMonitor()


def get_monitor() -> AcqMonitor:
    return _monitor
