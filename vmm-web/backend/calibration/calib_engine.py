"""
VMM3a calibration routines.
Ported logic from CalibrationModule / DAQWindow calibration tab in vmmsc.

Implemented:
  - Pedestal measurement        (I2C, per-channel sm5_sm0 scan)
  - Pulser DAC characterisation (I2C, 11-point sdp10 sweep)
  - Threshold DAC characterisation (I2C, 11-point sdt sweep)
  - Threshold measure/calibrate (I2C + sd-trim calculation)
  - S-curve (ACQ, sweep sdt or sdp10, efficiency per channel)
  - Reset latency / TP latency  (ACQ, sweep latency register)
"""
import asyncio
import copy
import logging
import math
import uuid

import numpy as np

from fec.socket import get_fec_socket
from fec.config_module import FECController
from fec.i2c import read_adc_mv
from acquisition.monitor import get_monitor

log = logging.getLogger(__name__)

# ── Job store (in-process, single-user) ──────────────────────────────────────

_jobs: dict[str, dict] = {}


def new_job() -> str:
    jid = uuid.uuid4().hex[:8]
    _jobs[jid] = {"status": "running", "progress": 0, "step": "starting", "result": None, "error": None}
    return jid


def update_job(jid: str, **kwargs):
    if jid in _jobs:
        _jobs[jid].update(kwargs)


def get_job(jid: str) -> dict | None:
    return _jobs.get(jid)


# ── DAC sweep constants (from vmmsc calibration_module.cpp) ──────────────────

_DAC_POINTS = [0, 100, 200, 300, 400, 500, 600, 700, 800, 900, 1000]

# Per-gain (sg register 0–7): min/max pulser DAC for S-curve range
_PULSER_MIN = [100, 50, 103, 53, 44, 26, 24, 20]
_PULSER_MAX = [600, 300, 879, 590, 460, 301, 227, 171]
_DEFAULT_THRESHOLD = 243   # sdt default for all gains

# Latency sweep ranges (from vmmsc)
_RESET_LAT_START = 42
_RESET_LAT_END   = 56   # inclusive
_TP_LAT_START    = 60
_TP_LAT_END      = 74

# ── Internal helpers ──────────────────────────────────────────────────────────

def _ctrl(fec_cfg: dict) -> FECController:
    return FECController(fec_cfg, get_fec_socket())


def _override_vmm(fec_cfg: dict, hi: int, vk: str, overrides: dict) -> dict:
    """Return a deep-copy of fec_cfg with VMM overrides applied."""
    cfg = copy.deepcopy(fec_cfg)
    hyb = next((h for h in cfg.get("hybrids", []) if h["hybrid"] == hi), None)
    if hyb and vk in hyb:
        hyb[vk].update(overrides)
    return cfg


def _override_fec(fec_cfg: dict, overrides: dict) -> dict:
    """Return a deep-copy of fec_cfg with top-level field overrides."""
    cfg = copy.deepcopy(fec_cfg)
    cfg.update(overrides)
    return cfg


async def _i2c(fec_ip: str, hi: int, vi: int, ctr: int) -> int | None:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, read_adc_mv, fec_ip, hi, vi, ctr)


async def _brief_acq(fec_cfg: dict, duration_ms: int = 300):
    """Start ACQ, wait, stop ACQ. Returns {vmm_id_str: [64 counts]}."""
    ctrl = _ctrl(fec_cfg)
    monitor = get_monitor()
    monitor.hist.reset()
    if not monitor._thread or not monitor._thread.is_alive():
        monitor.start({"fecs": [fec_cfg]})
    await ctrl.acq_on()
    await asyncio.sleep(duration_ms / 1000.0)
    await ctrl.acq_off()
    snap = monitor.hist.snapshot()
    # ch_occ is a 2-D list: [n_vmm][n_ch]
    ch_occ = snap.get("ch_occ", [])
    return {str(v): ch_occ[v] for v in range(len(ch_occ))}


# ── 1. Pedestal measurement ────────────────────────────────────────────────────

async def measure_pedestal(fec_cfg: dict) -> dict:
    """
    Measure per-channel baseline (no signal) via on-chip ADC.
    Sets sm5_sm0 = channel_number for each channel and reads I2C.
    sm = 0, st = 0, smx = 0 during measurement.
    Returns {vmm_key: {pedestals_mv: [...64 values], stats: {...}}}.
    """
    fec_ip = fec_cfg["ip_fec"]
    results = {}

    for hyb in fec_cfg.get("hybrids", []):
        hi = hyb["hybrid"]
        for vi, vk in enumerate(["vmm0", "vmm1"]):
            if vk not in hyb:
                continue

            pedestals: list[int | None] = []
            ctr = 1

            for ch in range(64):
                cfg = _override_vmm(fec_cfg, hi, vk, {
                    "sm5_sm0": ch, "st": 0, "sm": 0, "smx": 0,
                })
                await _ctrl(cfg).config_vmm(hi, vi)
                await asyncio.sleep(0.02)   # let VMM MO settle after sm5_sm0 change
                mv = await _i2c(fec_ip, hi, vi, ctr)
                pedestals.append(mv)
                ctr += 3

            valid = [v for v in pedestals if v is not None]
            stats = {}
            if valid:
                arr = np.array(valid, dtype=float)
                stats = {
                    "mean":   round(float(np.mean(arr)), 2),
                    "stddev": round(float(np.std(arr)), 2),
                    "min":    int(np.min(arr)),
                    "max":    int(np.max(arr)),
                    "bad":    bool(np.ptp(arr) > 10 or np.std(arr) > 5),
                }

            label = f"fec{fec_cfg.get('fec',0)}_hyb{hi}_{vk}"
            results[label] = {"pedestals_mv": pedestals, "stats": stats}

    return results


# ── 2. Pulser DAC characterisation ─────────────────────────────────────────────

async def measure_pulser_dac(fec_cfg: dict) -> dict:
    """
    Measure on-chip ADC vs. pulser DAC at 11 points (0–1000).
    sm5_sm0 = 64 (internal=1, Pulser DAC monitor).
    Returns {vmm_key: {dac: [...], mv: [...]}}.
    """
    fec_ip = fec_cfg["ip_fec"]
    results = {}

    for hyb in fec_cfg.get("hybrids", []):
        hi = hyb["hybrid"]

        for vi, vk in enumerate(["vmm0", "vmm1"]):
            if vk not in hyb:
                continue

            mv_vals: list[int | None] = []
            ctr = 1

            for dac in _DAC_POINTS:
                cfg = _override_vmm(fec_cfg, hi, vk, {
                    "sm5_sm0": 64, "sdp10": dac,
                })
                await _ctrl(cfg).config_vmm(hi, vi)
                await asyncio.sleep(0.020)   # DAC settle time before ADS1115 conversion
                mv = await _i2c(fec_ip, hi, vi, ctr)
                mv_vals.append(mv)
                ctr += 3

            label = f"fec{fec_cfg.get('fec',0)}_hyb{hi}_{vk}"
            results[label] = {"dac": list(_DAC_POINTS), "mv": mv_vals}

    return results


# ── 3. Threshold DAC characterisation ─────────────────────────────────────────

async def measure_threshold_dac(fec_cfg: dict) -> dict:
    """
    Measure on-chip ADC vs. threshold DAC at 11 points (0–1000).
    sm5_sm0 = 65 (internal=2, Threshold DAC monitor).
    Returns {vmm_key: {dac: [...], mv: [...]}}.
    """
    fec_ip = fec_cfg["ip_fec"]
    results = {}

    for hyb in fec_cfg.get("hybrids", []):
        hi = hyb["hybrid"]
        for vi, vk in enumerate(["vmm0", "vmm1"]):
            if vk not in hyb:
                continue

            mv_vals: list[int | None] = []
            ctr = 1

            for dac in _DAC_POINTS:
                cfg = _override_vmm(fec_cfg, hi, vk, {
                    "sm5_sm0": 65, "sdt": dac,
                })
                await _ctrl(cfg).config_vmm(hi, vi)
                await asyncio.sleep(0.05)   # let threshold DAC output settle after sdt change
                mv = await _i2c(fec_ip, hi, vi, ctr)
                mv_vals.append(mv)
                ctr += 3

            label = f"fec{fec_cfg.get('fec',0)}_hyb{hi}_{vk}"
            results[label] = {"dac": list(_DAC_POINTS), "mv": mv_vals}

    return results


# ── 4. Threshold measure / calibrate ─────────────────────────────────────────

async def run_threshold(job_id: str, fec_cfg: dict, mode: str, delta_mv: float):
    """
    mode = "measure": read threshold mV per channel via sm5_sm0=65.
    mode = "calibrate": measure pedestals + threshold DAC response,
                        then calculate per-channel sd trims.
    Writes result to job store.
    """
    try:
        fec_ip = fec_cfg["ip_fec"]
        results = {}
        hybrids = fec_cfg.get("hybrids", [])
        n_vmms = sum(2 for hyb in hybrids for vk in ["vmm0","vmm1"] if vk in hyb)
        done = 0

        for hyb in hybrids:
            hi = hyb["hybrid"]
            for vi, vk in enumerate(["vmm0", "vmm1"]):
                if vk not in hyb:
                    continue
                vmm = hyb[vk]
                label = f"fec{fec_cfg.get('fec',0)}_hyb{hi}_{vk}"

                if mode == "measure":
                    # Read threshold per channel: sm5_sm0=65 gives the threshold
                    # DAC output; we read it at the current sdt setting.
                    thresholds: list[int | None] = []
                    ctr = 1
                    for ch in range(64):
                        # Route threshold to monitor
                        cfg = _override_vmm(fec_cfg, hi, vk, {
                            "sm5_sm0": 65, "st": 0, "sm": 0,
                        })
                        await _ctrl(cfg).config_vmm(hi, vi)
                        await asyncio.sleep(0.02)
                        mv = await _i2c(fec_ip, hi, vi, ctr)
                        thresholds.append(mv)
                        ctr += 3
                    results[label] = {"thresholds_mv": thresholds, "mode": "measure"}

                elif mode == "calibrate":
                    update_job(job_id, step=f"Measuring pedestals {label}")

                    # Step 1: measure pedestal per channel
                    pedestals: list[int] = []
                    ctr = 1
                    for ch in range(64):
                        cfg = _override_vmm(fec_cfg, hi, vk, {
                            "sm5_sm0": ch, "st": 0, "sm": 0, "smx": 0,
                        })
                        await _ctrl(cfg).config_vmm(hi, vi)
                        await asyncio.sleep(0.02)
                        mv = await _i2c(fec_ip, hi, vi, ctr)
                        pedestals.append(mv if mv is not None else 0)
                        ctr += 3

                    update_job(job_id, step=f"Characterising threshold DAC {label}")

                    # Step 2: threshold DAC characterisation (11 points)
                    thr_dac_mv: list[int] = []
                    ctr = 1000
                    for dac in _DAC_POINTS:
                        cfg = _override_vmm(fec_cfg, hi, vk, {
                            "sm5_sm0": 65, "sdt": dac,
                        })
                        await _ctrl(cfg).config_vmm(hi, vi)
                        await asyncio.sleep(0.05)
                        mv = await _i2c(fec_ip, hi, vi, ctr)
                        thr_dac_mv.append(mv if mv is not None else dac)
                        ctr += 3

                    # Step 3: fit threshold DAC response (linear, points 2-10)
                    # thr_mv = slope * dac + offset
                    fit_dac = np.array(_DAC_POINTS[2:], dtype=float)
                    fit_mv  = np.array(thr_dac_mv[2:], dtype=float)
                    if len(fit_dac) >= 2 and np.ptp(fit_dac) > 0:
                        coeffs = np.polyfit(fit_dac, fit_mv, 1)
                        slope, offset = float(coeffs[0]), float(coeffs[1])
                    else:
                        slope, offset = 1.0, 0.0

                    def dac_to_mv(d): return slope * d + offset
                    def mv_to_dac(m): return (m - offset) / slope if slope != 0 else 0

                    # Step 4: calculate target sdt so that all channels sit at
                    # (pedestal + delta_mv). The per-channel sd trim fine-tunes.
                    # Global threshold: aim for mean pedestal + delta_mv
                    mean_ped = float(np.mean(pedestals))
                    target_thr_mv = mean_ped + delta_mv
                    global_sdt = int(round(max(0, min(1023, mv_to_dac(target_thr_mv)))))

                    # Per-channel sd trim: 0–31, each step ≈ (threshold_range / 31)
                    # Trim to equalize actual threshold across channels.
                    thr_range_mv = abs(dac_to_mv(31) - dac_to_mv(0))
                    step_mv = thr_range_mv / 31.0 if thr_range_mv > 0 else 1.0
                    sd_trims: list[int] = []
                    for ped in pedestals:
                        # offset needed to hit target: positive = raise threshold
                        offset_mv = (mean_ped - ped)   # compensate pedestal spread
                        trim = int(round(offset_mv / step_mv + 15.5))
                        sd_trims.append(max(0, min(31, trim)))

                    results[label] = {
                        "mode": "calibrate",
                        "pedestals_mv": pedestals,
                        "thr_dac_points": {"dac": list(_DAC_POINTS), "mv": thr_dac_mv},
                        "dac_fit": {"slope": round(slope, 4), "offset": round(offset, 2)},
                        "global_sdt": global_sdt,
                        "sd_trims": sd_trims,
                        "target_mv": round(target_thr_mv, 1),
                    }

                done += 1
                update_job(job_id, progress=int(done * 100 / max(n_vmms, 1)))

        update_job(job_id, status="done", progress=100, result=results, step="complete")

    except Exception as exc:
        log.exception("Threshold calibration error")
        update_job(job_id, status="error", error=str(exc))


# ── 5. S-curve ────────────────────────────────────────────────────────────────

async def run_scurve(job_id: str, fec_cfg: dict, params: dict):
    """
    S-curve: sweeps threshold (scan_type=0) or pulse height (scan_type=1).
    params keys:
      hybrid_id (int), vmm_id (0|1), scan_type (0|1),
      scan_width (int, 20–200), threshold (int, -1=auto),
      pulse_height (int, -1=auto), acq_ms (int, default 300).
    Writes per-channel efficiency curves + 50% threshold to job store.
    """
    try:
        hi          = int(params.get("hybrid_id", 0))
        vi          = int(params.get("vmm_id", 0))
        scan_type   = int(params.get("scan_type", 0))   # 0=threshold, 1=pulser
        scan_width  = int(params.get("scan_width", 60))
        acq_ms      = int(params.get("acq_ms", 300))

        hyb = next((h for h in fec_cfg.get("hybrids", []) if h["hybrid"] == hi), None)
        if not hyb:
            update_job(job_id, status="error", error=f"Hybrid {hi} not in config"); return

        vk  = f"vmm{vi}"
        vmm = hyb.get(vk, {})
        sg  = int(vmm.get("sg", 2))

        # Auto-choose DAC centres
        if scan_type == 0:   # threshold scan
            ph  = int(params.get("pulse_height", -1))
            if ph < 0:
                ph = (_PULSER_MIN[sg] + _PULSER_MAX[sg]) // 2
            thr_centre = int(params.get("threshold", -1))
            if thr_centre < 0:
                thr_centre = _DEFAULT_THRESHOLD
            dac_start = max(0,    thr_centre - scan_width // 2)
            dac_end   = min(1023, thr_centre + scan_width // 2)
            step      = max(1, (dac_end - dac_start) // 30)
            dac_vals  = list(range(dac_start, dac_end + 1, step))
            base_ovr  = {"st": 1, "sm5_sm0": 64, "sdp10": ph}
        else:                # pulse height scan
            thr = int(params.get("threshold", -1))
            if thr < 0:
                thr = _DEFAULT_THRESHOLD
            ph_centre = int(params.get("pulse_height", -1))
            if ph_centre < 0:
                ph_centre = (_PULSER_MIN[sg] + _PULSER_MAX[sg]) // 2
            dac_start = max(0,    ph_centre - scan_width // 2)
            dac_end   = min(1023, ph_centre + scan_width // 2)
            step      = max(1, (dac_end - dac_start) // 30)
            dac_vals  = list(range(dac_start, dac_end + 1, step))
            base_ovr  = {"st": 1, "sm5_sm0": 65, "sdt": thr}

        n_steps = len(dac_vals)
        # hits_per_step[step][channel]
        hits_matrix = np.zeros((n_steps, 64), dtype=np.int64)

        for idx, dac in enumerate(dac_vals):
            update_job(job_id, progress=int(idx * 90 / n_steps),
                       step=f"Step {idx+1}/{n_steps} — DAC={dac}")

            step_ovr = dict(base_ovr)
            if scan_type == 0:
                step_ovr["sdt"] = dac
            else:
                step_ovr["sdp10"] = dac

            cfg = _override_vmm(fec_cfg, hi, vk, step_ovr)
            await _ctrl(cfg).config_vmm(hi, vi)
            await asyncio.sleep(0.02)

            occ = await _brief_acq(cfg, acq_ms)
            # vmm_id in data is the hardware index; typically vi for this VMM
            vmm_occ = occ.get(str(vi), [0] * 64)
            hits_matrix[idx, :] = vmm_occ[:64]

        update_job(job_id, step="Fitting S-curves", progress=92)

        # Normalise: max hits across all steps per channel
        peak = hits_matrix.max(axis=0).astype(float)
        eff_matrix = np.where(peak > 0, hits_matrix / peak, 0.0)

        per_channel: dict[str, dict] = {}
        for ch in range(64):
            eff = eff_matrix[:, ch].tolist()
            fit = _fit_scurve_50pct(dac_vals, eff)
            per_channel[str(ch)] = {
                "hits": hits_matrix[:, ch].tolist(),
                "efficiency": [round(e, 4) for e in eff],
                "fit": fit,
            }

        result = {
            "scan_type": scan_type,
            "dac_values": dac_vals,
            "acq_ms": acq_ms,
            "hybrid_id": hi, "vmm_id": vi,
            "per_channel": per_channel,
        }
        update_job(job_id, status="done", progress=100, result=result, step="complete")

    except Exception as exc:
        log.exception("S-curve error")
        update_job(job_id, status="error", error=str(exc))


def _fit_scurve_50pct(dac_vals: list, efficiencies: list) -> dict | None:
    """Find the 50 % threshold by linear interpolation; estimate sigma from slope."""
    eff = np.array(efficiencies, dtype=float)
    dac = np.array(dac_vals,    dtype=float)
    if eff.max() < 0.05:
        return None
    # For threshold scan: efficiency falls with increasing DAC (1→0).
    # For pulse scan: efficiency rises (0→1).
    # Determine direction and flip if needed so we work with a rising curve.
    rising = bool(eff[-1] > eff[0])
    e = eff if rising else 1.0 - eff

    # Find crossing of 0.5 by linear interpolation
    idx = int(np.searchsorted(e, 0.5))
    if idx == 0:
        mu = float(dac[0])
    elif idx >= len(dac):
        mu = float(dac[-1])
    else:
        y0, y1 = float(e[idx-1]), float(e[idx])
        x0, x1 = float(dac[idx-1]), float(dac[idx])
        mu = x0 + (0.5 - y0) * (x1 - x0) / (y1 - y0) if (y1 - y0) != 0 else (x0 + x1) / 2

    # Sigma from max slope: sigma ≈ 1 / (sqrt(2π) × max_slope)
    slopes = np.diff(e) / np.maximum(np.diff(dac), 1e-6)
    max_slope = float(np.max(np.abs(slopes)))
    sigma = 1.0 / (math.sqrt(2 * math.pi) * max_slope) if max_slope > 1e-6 else 0.0

    return {"mu": round(mu, 1), "sigma": round(sigma, 1), "rising": rising}


# ── 6. Reset latency / TP latency ─────────────────────────────────────────────

async def run_latency(job_id: str, fec_cfg: dict, latency_type: str,
                      channel: int, threshold: int):
    """
    latency_type: "reset" or "tp".
    Sweeps latency_reset (42–56) or tp_latency (60–74).
    For each value: reconfigures FEC, fires test pulse, reads BCID modal bin.
    Finds the latency that maximises hits (centre of the working range).
    """
    try:
        if latency_type == "reset":
            lat_range = list(range(_RESET_LAT_START, _RESET_LAT_END + 1))
            lat_key   = "latency_reset"
        else:
            lat_range = list(range(_TP_LAT_START, _TP_LAT_END + 1))
            lat_key   = "tp_latency"

        fec_ip  = fec_cfg["ip_fec"]
        ref_bcid_bin = int(fec_cfg.get("tp_offset_first", 0)) >> 5  # same binning as monitor

        # Pick one VMM/hybrid to use
        hyb = (fec_cfg.get("hybrids") or [None])[0]
        if not hyb:
            update_job(job_id, status="error", error="No hybrids in config"); return
        hi = hyb["hybrid"]

        # Choose channel: auto = first channel
        ch = channel if channel >= 0 else 0
        vi, vk = 0, "vmm0"

        # Enable test pulse on one channel, threshold set
        thr = threshold if threshold > 0 else _DEFAULT_THRESHOLD
        ch_overrides = {"st": 1, "sm": 0, "sdt": thr, "sm5_sm0": 64, "sdp10": 400}
        hyb_overrides = {"TP_disable": 0, "TP_skew": 4}

        sweep: list[dict] = []
        n = len(lat_range)

        for idx, lat_val in enumerate(lat_range):
            update_job(job_id, progress=int(idx * 90 / n),
                       step=f"Latency {lat_val} ({idx+1}/{n})")

            # Override the latency register + enable test pulse
            cfg = _override_fec(fec_cfg, {lat_key: lat_val})
            # Override hybrid TP settings
            for h in cfg.get("hybrids", []):
                if h["hybrid"] == hi:
                    h.update(hyb_overrides)
            # Override VMM channel
            cfg = _override_vmm(cfg, hi, vk, ch_overrides)

            ctrl = _ctrl(cfg)
            await ctrl.config_fec()
            await ctrl.config_hybrid(hi)
            await ctrl.config_vmm(hi, vi)
            await asyncio.sleep(0.02)

            monitor = get_monitor()
            monitor.hist.reset()
            if not monitor._thread or not monitor._thread.is_alive():
                monitor.start({"fecs": [cfg]})
            await ctrl.acq_on()
            await asyncio.sleep(0.4)
            await ctrl.acq_off()

            snap = monitor.hist.snapshot()
            total_hits = int(snap.get("total_hits", 0))

            # Modal BCID bin for this VMM
            bcid_arr = np.array(snap.get("bcid_per_vmm", {}).get(str(vi), [0]*128))
            modal_bin = int(np.argmax(bcid_arr)) if bcid_arr.sum() > 0 else -1
            modal_bcid = modal_bin * 32   # centre of bin

            sweep.append({
                lat_key:    lat_val,
                "hits":     total_hits,
                "modal_bcid": modal_bcid,
                "bcid_bin": modal_bin,
            })

        # Find optimal: maximise hits. If tie, pick closest to reference BCID.
        best = max(sweep, key=lambda s: (s["hits"], -abs(s["bcid_bin"] - ref_bcid_bin)))
        optimal = best[lat_key]

        result = {
            "latency_type": latency_type,
            "lat_key":      lat_key,
            "optimal":      optimal,
            "ref_bcid_bin": ref_bcid_bin,
            "sweep":        sweep,
        }
        update_job(job_id, status="done", progress=100, result=result, step="complete")

    except Exception as exc:
        log.exception("Latency calibration error")
        update_job(job_id, status="error", error=str(exc))
