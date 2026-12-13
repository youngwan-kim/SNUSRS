"""
Noisy and dead channels, judged from the hits in the live monitor.

Each channel is compared with the median of the unmasked channels of its VMM. This needs hits spread
over the whole chip (noise, a source, cosmics, test pulses); with a narrow beam the channels outside
it look dead.
"""
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

N_CH = 64


class CheckParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    noisy_factor: float = Field(5.0, ge=1.5, le=1000)      # noisy above this times the median
    dead_fraction: float = Field(0.1, ge=0, le=0.9)         # low below this times the median
    min_median: int = Field(20, ge=1)                       # fewer hits: not enough to judge


def fec_ids(fec: dict, senders: dict[str, set[int]]) -> set[int]:
    """FEC IDs in the data of one configured FEC: those seen from its IP, else the IP rule."""
    seen = senders.get(fec.get("ip_fec"), set())
    if seen:
        return seen
    try:
        return {int(str(fec["ip_fec"]).split(".")[-1]) % 16}
    except ValueError:
        return set()


def check(config: dict, hits: dict[int, np.ndarray], senders: dict[str, set[int]],
          params: CheckParams) -> dict:
    vmms = []
    for fec in config["fecs"]:
        ids = fec_ids(fec, senders)
        for hybrid in fec.get("hybrids", []):
            for chip in (0, 1):
                regs = hybrid.get(f"vmm{chip}")
                if regs is None:
                    continue
                vmm = int(hybrid["hybrid"]) * 2 + chip
                counts = sum((hits[i][vmm] for i in ids if i in hits), np.zeros(N_CH, np.int64))
                masked = [bool(regs.get(f"channel{ch:02d}", {}).get("sm")) for ch in range(N_CH)]
                vmms.append(_judge(fec, hybrid, chip, vmm, sorted(ids), counts, masked, params))
    return {"params": params.model_dump(), "vmms": vmms,
            "noisy": sum(len([c for c in v["channels"] if c["verdict"] == "noisy"]) for v in vmms),
            "dead": sum(len([c for c in v["channels"] if c["verdict"] != "noisy"]) for v in vmms)}


def _judge(fec, hybrid, chip, vmm, ids, counts, masked, params) -> dict:
    unmasked = [ch for ch in range(N_CH) if not masked[ch]]
    median = float(np.median(counts[unmasked])) if unmasked else 0.0
    result = {"fec": fec["fec"], "hybrid": int(hybrid["hybrid"]), "chip": chip, "vmm": vmm,
              "key": f"{ids[0]}.{vmm}" if ids else None, "hits": int(counts.sum()),
              "median": median, "masked": sum(masked), "channels": []}
    if not counts.any():
        result["status"] = "no hits"
        return result
    if median < params.min_median:
        # with few hits only the extremely noisy channels stand out
        result["status"] = "few hits"
        reference = max(median, 1.0)
        noisy = [ch for ch in unmasked if counts[ch] > params.noisy_factor * reference
                 and counts[ch] >= params.min_median * params.noisy_factor]
    else:
        result["status"] = "ok"
        noisy = [ch for ch in unmasked if counts[ch] > params.noisy_factor * median]
    low = ([ch for ch in unmasked if counts[ch] < params.dead_fraction * median]
           if result["status"] == "ok" else [])
    for ch in sorted(noisy + low):
        result["channels"].append({
            "channel": ch, "hits": int(counts[ch]),
            "ratio": round(counts[ch] / median, 2) if median else None,
            "verdict": "noisy" if ch in noisy else "dead" if counts[ch] == 0 else "low"})
    return result
