"""
The calibrations, after CalibrationModule in vmmsc (names of the functions there in brackets).

Each routine gets a Bench and its parameters and returns (result, changes). result is drawn by
frontend/js/calib_panel.js; changes are the register values that "Apply" would write to the active
configuration. The caller restores the hardware afterwards.
"""
import asyncio
import json
import math
import statistics
from dataclasses import dataclass
from typing import Callable, Literal

from pydantic import BaseModel, ConfigDict, Field

from calibration.bench import BcidOffsets, Bench, CalibrationError, ChargeCounter, Chip, HitCounter
from calibration.fit import fit_scurve
from core.events import events
from core.settings import settings

N_CH = 64
PULSER, THRESHOLD = 64, 65                  # sm5_sm0: signal on the monitoring output
DAC_POINTS = list(range(0, 1001, 100))
TRIMS = 32
HALF_TRIM_RANGE_MV = 16

# Indexed by the gain register sg
MIN_PULSER_DAC = [100, 50, 103, 53, 44, 26, 24, 20]
MAX_PULSER_DAC = [600, 300, 879, 590, 460, 301, 227, 171]
PULSE_SLOPE = [0.129, 0.245, 0.728, 1.107, 1.476, 2.166, 2.925, 3.94]           # mV per DAC
PULSE_OFFSET = [172.1, 176.5, 175, 162, 156.5, 163.5, 151.33, 141.33]           # mV
DEFAULT_THRESHOLD_DAC = 243

LATENCY_STEPS = 15
FIRST_RESET_LATENCY, FIRST_TP_LATENCY = 42, 60
TP_REFERENCE_BCID = 100


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChipParams(Params):
    vmm: str = "all"                        # "<fec>.<vmm>", e.g. "2.5"


class ThresholdParams(ChipParams):
    target_mv: int = Field(40, ge=1, le=500)


class NoiseParams(ChipParams):
    max_counts: int = Field(10, ge=1)
    acq_ms: int = Field(1000, ge=50, le=100_000)
    mask: bool = False


class ScurveParams(Params):
    vmm: str
    scan: Literal["threshold", "pulser"] = "threshold"
    pulser_dac: int = Field(0, ge=0, le=1023)               # 0: chosen for the gain
    threshold_dac: int = Field(0, ge=0, le=1023)            # 0: at the height of the pulse
    width: int = Field(60, ge=20, le=200)
    acq_ms: int = Field(1000, ge=50, le=100_000)


class HealthParams(ChipParams):
    acq_ms: int = Field(1000, ge=100, le=100_000)
    pulser_dac: int = Field(0, ge=0, le=1023)               # 0: middle of the range for the gain
    weak_fraction: float = Field(0.5, gt=0, lt=1)           # weak below this times the median
    charge_change: float = Field(0.1, gt=0, le=1)           # changed above this relative change


class LatencyParams(Params):
    channel: int = Field(8, ge=0, le=63)
    threshold_dac: int = Field(-1, ge=-1, le=1023)          # -1: 243, 0: as configured
    acq_ms: int = Field(500, ge=50, le=100_000)


def _gain(chip: Chip) -> int:
    return int(chip.regs.get("sg", 0))


def _centre_pulser_dac(chip: Chip) -> int:
    return round((MIN_PULSER_DAC[_gain(chip)] + MAX_PULSER_DAC[_gain(chip)]) / 2)


def _test_pulses(chip: Chip):
    """Enable test pulses on all channels; the two lowest gains need the large capacitor."""
    chip.set("st", 1)
    chip.set("sth", 1 if _gain(chip) <= 1 else 0)


def _line(dacs: list[int], values: list) -> tuple[float, float]:
    """Slope and offset of a DAC between the settings 200 and 1000."""
    low, high = dacs.index(200), dacs.index(1000)
    if values[low] is None or values[high] is None or values[high] <= values[low]:
        raise CalibrationError("The threshold DAC could not be measured")
    slope = (values[high] - values[low]) / (dacs[high] - dacs[low])
    return slope, values[high] - slope * dacs[high]


async def _sweep(bench: Bench, chip: Chip, monitor: int) -> list[int | None]:
    register = {PULSER: "sdp10", THRESHOLD: "sdt"}[monitor]
    values = []
    for dac in DAC_POINTS:
        chip.regs[register] = dac
        values.append(await bench.measure(chip, monitor))
    return values


# ── Measurements with the ADC only ───────────────────────────────────────────

async def _dac(bench: Bench, params: ChipParams, monitor: int):
    """[MeasurePulserOrThresholdDAC]"""
    chips, vmms = bench.select(params.vmm), []
    for n, chip in enumerate(chips):
        bench.progress(n / len(chips), chip.label)
        vmms.append({"label": chip.label, "dac": DAC_POINTS, "mv": await _sweep(bench, chip, monitor)})
    return {"vmms": vmms}, []


async def pulser_dac(bench, params):
    return await _dac(bench, params, PULSER)


async def threshold_dac(bench, params):
    return await _dac(bench, params, THRESHOLD)


async def _channels(bench: Bench, chip: Chip, smx: int, done: float, share: float) -> list[int | None]:
    """Monitoring output of every channel. smx 0: analog output (pedestal), 1: trimmed threshold."""
    chip.set("st", 0)
    chip.set("smx", smx)
    values = []
    for ch in range(N_CH):
        bench.progress(done + share * ch / N_CH, f"{chip.label}, channel {ch}")
        values.append(await bench.measure(chip, ch))
    return values


async def pedestal(bench: Bench, params: ChipParams):
    """[MeasurePedestalOrThreshold(true, false)]"""
    chips = bench.select(params.vmm)
    return {"vmms": [{"label": chip.label, "pedestal": await _channels(
        bench, chip, 0, n / len(chips), 1 / len(chips))} for n, chip in enumerate(chips)]}, []


async def threshold(bench: Bench, params: ChipParams):
    """[MeasurePedestalOrThreshold(false, false)]"""
    chips, vmms = bench.select(params.vmm), []
    share = 0.5 / len(chips)
    for n, chip in enumerate(chips):
        vmms.append({"label": chip.label,
                     "pedestal": await _channels(bench, chip, 0, 2 * n * share, share),
                     "threshold": await _channels(bench, chip, 1, (2 * n + 1) * share, share)})
    return {"vmms": vmms}, []


# ── Threshold calibrations ───────────────────────────────────────────────────

async def threshold_mv(bench: Bench, params: ThresholdParams):
    """
    Same threshold above its own pedestal for every channel [MeasurePedestalOrThreshold(false, true)]:
    the global threshold is set half a trim range too high, then sd (0–31, about −1 mV per step)
    lowers each channel to the target. Masks stay as they are; vmmsc removes them.
    """
    chips, vmms, changes = bench.select(params.vmm), [], []
    share = 1 / len(chips)
    for n, chip in enumerate(chips):
        bench.progress(n * share, f"{chip.label}, threshold DAC")
        old_trims = chip.get("sd")
        slope, offset = _line(DAC_POINTS, await _sweep(bench, chip, THRESHOLD))
        pedestals = await _channels(bench, chip, 0, n * share, 0.1 * share)
        good = [p for p in pedestals if p is not None and 150 < p < 200]
        if not good:
            raise CalibrationError(f"{chip.label}: no channel has a pedestal between 150 and 200 mV")
        wanted = statistics.mean(good) + params.target_mv + HALF_TRIM_RANGE_MV
        sdt = round((wanted - offset) / slope)
        if not 0 <= sdt <= 1023:
            raise CalibrationError(f"{chip.label}: {params.target_mv} mV is outside the DAC range")
        chip.regs["sdt"] = sdt
        chip.set("smx", 1)
        trims, reached = [], []
        for ch in range(N_CH):
            bench.progress((n + 0.1 + 0.9 * ch / N_CH) * share, f"{chip.label}, trim of channel {ch}")
            trim, value = old_trims[ch], None
            if pedestals[ch] is not None:
                found = await _find_trim(bench, chip, ch, pedestals[ch], params.target_mv)
                if found:
                    trim, value = found
            chip.channel(ch)["sd"] = trim
            trims.append(trim)
            reached.append(value)
        vmms.append({"label": chip.label, "pedestal": pedestals, "reached": reached, "trims": trims,
                     "sdt": sdt, "target_mv": params.target_mv})
        changes.append(chip.change({"sdt": sdt}, {"sd": trims, "smx": [0] * N_CH}))
    return {"vmms": vmms}, changes


async def _find_trim(bench: Bench, chip: Chip, ch: int, pedestal_mv: int,
                     target_mv: int) -> tuple[int, int] | None:
    """(trim, threshold above pedestal) closest to the target."""
    best = None
    for trim in range(TRIMS):
        chip.channel(ch)["sd"] = trim
        value = await bench.measure(chip, ch)
        if value is None:
            continue
        above = value - pedestal_mv
        if best is None or abs(above - target_mv) <= abs(best[1] - target_mv):
            best = trim, above
        elif above < target_mv and abs(above - target_mv) > abs(best[1] - target_mv) + 1:
            break       # passed the target, by more than the 1 mV resolution of the ADC
    return best


async def noise_trim(bench: Bench, params: NoiseParams):
    """
    Raise the threshold of noisy channels only [DoCalibrationStep, m_dataUse 2 and 3]: while a
    channel counts max_counts or more hits, its trim sd is lowered by one step. A channel that is
    still noisy at trim 0 is masked if wanted. Channels masked by the user stay masked.
    """
    chips = bench.select(params.vmm)
    for chip in bench.chips:
        chip.set("st", 0)
        chip.set("sth", 0)
        if chip not in chips:
            chip.set("sm", 1)
    before = {c.key: c.get("sd") for c in chips}
    masked = {c.key: [] for c in chips}
    await bench.send_all()
    first = None
    for step in range(TRIMS + 2):
        bench.progress(step / (TRIMS + 2), f"Noise measurement {step + 1}")
        counter = HitCounter()
        await bench.acquire(counter, params.acq_ms / 1000)
        first = first or counter
        changed = []
        for chip in chips:
            counts, masks = counter.of(chip), chip.get("sm")
            noisy = [ch for ch in range(N_CH) if not masks[ch] and counts[ch] >= params.max_counts]
            for ch in noisy:
                registers = chip.channel(ch)
                if int(registers.get("sd", 0)) > 0:
                    registers["sd"] = int(registers["sd"]) - 1
                elif params.mask:
                    registers["sm"] = 1
                    masked[chip.key].append(ch)
                else:
                    continue
                if chip not in changed:
                    changed.append(chip)
        if not changed:
            break
        for chip in changed:
            await bench.send(chip)
    vmms, changes = [], []
    for chip in chips:
        counts, masks, trims = counter.of(chip), chip.get("sm"), chip.get("sd")
        vmms.append({"label": chip.label, "max_counts": params.max_counts,
                     "counts_before": first.of(chip).tolist(), "counts_after": counts.tolist(),
                     "trims_before": before[chip.key], "trims": trims, "masked": masked[chip.key],
                     "still_noisy": [ch for ch in range(N_CH)
                                     if not masks[ch] and counts[ch] >= params.max_counts]})
        if trims != before[chip.key] or masked[chip.key]:
            changes.append(chip.change(channels={"sd": trims, "sm": masks}))
    return {"vmms": vmms}, changes


# ── Calibrations with test pulses ────────────────────────────────────────────

async def scurve(bench: Bench, params: ScurveParams):
    """
    Hit rate of every channel while the threshold or the pulser is scanned over the other one
    [StartCalibration mode 6, FitSCurve]. The scan is plotted against the DAC voltage measured.
    """
    if params.vmm == "all":
        raise CalibrationError("Select one VMM for the S-curve")
    chip, = bench.select(params.vmm)
    for other in bench.chips:
        other.set("st", 0)
        if other is not chip:
            other.set("sm", 1)
    _test_pulses(chip)
    chip.hybrid["TP_skew"] = 0
    gain = _gain(chip)
    pulser = params.pulser_dac or _centre_pulser_dac(chip)
    height_mv = PULSE_SLOPE[gain] * pulser + PULSE_OFFSET[gain]
    thr = params.threshold_dac or round((height_mv - 25.182) / 0.801)
    if not 0 <= thr <= 1023:
        raise CalibrationError(f"The pulse of {height_mv:.0f} mV is outside the threshold range. "
                               "Choose a smaller pulser DAC.")
    chip.regs.update(sdp10=pulser, sdt=thr)
    await bench.send_all()

    scan_threshold = params.scan == "threshold"
    register, monitor, centre = (("sdt", THRESHOLD, thr) if scan_threshold
                                 else ("sdp10", PULSER, pulser))
    fixed_mv = await bench.measure(chip, PULSER if scan_threshold else THRESHOLD)
    dacs = list(range(max(0, centre - params.width // 2), min(1023, centre + params.width // 2) + 1))
    used, mvs, rates = [], [], []
    for n, dac in enumerate(dacs):
        bench.progress(n / len(dacs), f"{chip.label}, {params.scan} DAC {dac}")
        chip.regs[register] = dac
        mv = await bench.measure(chip, monitor)
        if mv is None:
            continue
        counter = HitCounter()
        seconds = await bench.acquire(counter, params.acq_ms / 1000, [chip.fec["fec"]])
        used.append(dac)
        mvs.append(mv)
        rates.append(counter.of(chip) / seconds / 1000)
    if not any(r.any() for r in rates):
        raise CalibrationError("No hits arrived. Check the link, the mask and the test pulse settings "
                               "(TP_disable, tp_number).")
    bench.progress(1, "Fitting")
    per_channel = [[float(r[ch]) for r in rates] for ch in range(N_CH)]
    fits = await asyncio.to_thread(
        lambda: [fit_scurve(mvs, rate, not scan_threshold) for rate in per_channel])
    return {"label": chip.label, "scan": params.scan, "dac": used, "mv": mvs, "acq_ms": params.acq_ms,
            "pulser_dac": pulser, "threshold_dac": thr, "fixed_mv": fixed_mv,
            "masked": [ch for ch, m in enumerate(chip.get("sm")) if m],
            "rate_khz": [[round(v, 4) for v in rate] for rate in per_channel], "fits": fits}, []


async def _latency(bench: Bench, params: LatencyParams, register: str, first: int,
                   reference: int | None):
    """
    Find the latency for which the BCID of test pulse hits agrees with the reference
    [DoCalibrationStep modes 11 and 12, CalculateLatency].
    """
    for chip in bench.chips:
        _test_pulses(chip)
        chip.set("st", 0)
        chip.set("sm", 1)
        chip.channel(params.channel).update(st=1, sm=0)
        chip.hybrid["TP_skew"] = 4
        chip.regs["sdp10"] = _centre_pulser_dac(chip)
        if params.threshold_dac:
            chip.regs["sdt"] = (DEFAULT_THRESHOLD_DAC if params.threshold_dac < 0
                                else params.threshold_dac)
    for fec in bench.config["fecs"]:
        fec["debug_data_format"] = 1
        if reference is not None:
            fec["tp_offset_first"] = reference
    settings = list(range(first, first + LATENCY_STEPS))
    offsets = {fec["fec"]: [] for fec in bench.config["fecs"]}
    for n, value in enumerate(settings):
        bench.progress(n / len(settings), f"{register} = {value}")
        for fec in bench.config["fecs"]:
            fec[register] = value
        await bench.send_all()
        collector = BcidOffsets(params.channel, reference)
        await bench.acquire(collector, params.acq_ms / 1000)
        for number, values in offsets.items():
            # the median ignores the few noise hits, which have arbitrary BCIDs
            medians = [statistics.median(map(int, hits)) for chip in bench.chips
                       if chip.fec["fec"] == number and len(hits := collector.of(chip))]
            values.append(statistics.mean(medians) if medians else None)

    fecs, changes = [], []
    for number, values in offsets.items():
        measured = [(abs(v), s) for v, s in zip(values, settings) if v is not None]
        # vmmsc accepts the smallest offset however large; more than 1 BC means it was not found
        best = min(measured)[1] if measured and min(measured)[0] <= 1 else None
        fecs.append({"label": f"FEC {number}", "offsets": values, "best": best,
                     "hits": bool(measured)})
        if best is not None:
            changes.append({"fec": number, "hybrid": None, "vmm": None, "values": {register: best},
                            "channels": {}})
    if not any(f["hits"] for f in fecs):
        raise CalibrationError(f"No hits on channel {params.channel}. Choose another channel or a "
                               "lower threshold.")
    return {"register": register, "settings": settings, "fecs": fecs}, changes


async def latency_reset(bench, params):
    return await _latency(bench, params, "latency_reset", FIRST_RESET_LATENCY, None)


async def latency_tp(bench, params):
    return await _latency(bench, params, "tp_latency", FIRST_TP_LATENCY, TP_REFERENCE_BCID)


# ── Health check ─────────────────────────────────────────────────────────────

NOMINAL_PEDESTAL_MV = 170


def _last_health() -> dict | None:
    """The last saved health check, for the comparison."""
    files = sorted((settings.data_dir / "calibration").glob("*_health.json"))
    for path in reversed(files):
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            continue
    return None


async def health(bench: Bench, params: HealthParams):
    """
    Test pulses on every channel with a threshold half-way to the pulse, so every working channel
    sees every pulse. Each channel is compared with the median of its VMM (dead, weak), and its mean
    charge with the last health check made with the same settings (changed).
    """
    chips = bench.select(params.vmm)
    used = {}
    for chip in bench.chips:
        chip.set("st", 0)
        if chip not in chips:
            chip.set("sm", 1)
    for chip in chips:
        _test_pulses(chip)
        gain = _gain(chip)
        pulser = params.pulser_dac or _centre_pulser_dac(chip)
        height_mv = PULSE_SLOPE[gain] * pulser + PULSE_OFFSET[gain]
        sdt = min(1023, max(0, round(((height_mv + NOMINAL_PEDESTAL_MV) / 2 - 25.182) / 0.801)))
        chip.regs.update(sdp10=pulser, sdt=sdt)
        used[chip.key] = {"gain": gain, "pulser_dac": pulser, "threshold_dac": sdt}
    await bench.send_all()
    bench.progress(0.2, "Test pulses on all channels")
    counter = ChargeCounter()
    seconds = await bench.acquire(counter, params.acq_ms / 1000)

    last = _last_health()
    earlier = {v["key"]: v for v in last["result"]["vmms"]} if last else {}
    vmms, problems = [], []
    for chip in chips:
        hits = counter.of(chip)
        mean, rms = counter.charge(chip)
        masks = chip.get("sm")
        active = [ch for ch in range(N_CH) if not masks[ch]]
        median = float(statistics.median(hits[active])) if active else 0.0
        dead = [ch for ch in active if hits[ch] == 0] if median else []
        weak = [ch for ch in active if 0 < hits[ch] < params.weak_fraction * median]
        before = earlier.get(chip.key)
        comparable = before is not None and before.get("settings") == used[chip.key]
        changed = []
        if comparable:
            for ch in active:
                old, new = before["adc_mean"][ch], mean[ch]
                if old and not math.isnan(new) and abs(new - old) > params.charge_change * old:
                    changed.append({"channel": ch, "before": round(old, 1), "after": round(float(new), 1)})
        newly_dead = [ch for ch in dead if comparable and before["hits"][ch] > 0]
        vmms.append({
            "label": chip.label, "key": chip.key, "settings": used[chip.key],
            "hits": hits.tolist(), "median": median, "rate_hz": round(median / seconds, 1),
            "adc_mean": [None if math.isnan(m) else round(float(m), 1) for m in mean],
            "adc_rms": [None if math.isnan(r) else round(float(r), 1) for r in rms],
            "masked": [ch for ch in range(N_CH) if masks[ch]],
            "dead": dead, "weak": weak, "changed": changed, "newly_dead": newly_dead,
            "previous": ({"time": last["time"], "hits": before["hits"], "adc_mean": before["adc_mean"]}
                         if comparable else None),
        })
        if not median:
            problems.append(f"{chip.label}: no test pulse hits")
        elif dead or weak or changed:
            problems.append(f"{chip.label}: " + ", ".join(
                f"{len(x)} {name}" for x, name in ((dead, "dead"), (weak, "weak"), (changed, "changed charge")) if x))
    if not any(v["median"] for v in vmms):
        raise CalibrationError("No test pulse hits arrived. Check the links and the test pulse settings "
                               "(TP_disable, tp_number).")
    for problem in problems:
        events.warning(f"Health check: {problem}")
    if not problems:
        events.info("Health check: all channels respond" + (" as last time" if earlier else ""))
    return {"vmms": vmms, "acq_ms": params.acq_ms,
            "compared_with": last["time"] if last and earlier else None}, []


@dataclass(frozen=True)
class Kind:
    title: str
    params: type[Params]
    routine: Callable


KINDS = {
    "pedestal": Kind("Pedestal measurement", ChipParams, pedestal),
    "threshold": Kind("Threshold measurement", ChipParams, threshold),
    "threshold_mv": Kind("Threshold calibration", ThresholdParams, threshold_mv),
    "noise_trim": Kind("Noise trim", NoiseParams, noise_trim),
    "scurve": Kind("S-curve", ScurveParams, scurve),
    "latency_reset": Kind("Reset latency calibration", LatencyParams, latency_reset),
    "latency_tp": Kind("TP latency calibration", LatencyParams, latency_tp),
    "pulser_dac": Kind("Pulser DAC measurement", ChipParams, pulser_dac),
    "threshold_dac": Kind("Threshold DAC measurement", ChipParams, threshold_dac),
    "health": Kind("Health check", HealthParams, health),
}
