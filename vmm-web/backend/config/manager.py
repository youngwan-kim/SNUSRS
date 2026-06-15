"""Config file management — reads/writes the existing vmmsc JSON format."""
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

CONFIGS_DIR = Path(__file__).parent.parent.parent.parent / "vmmsc" / "configs"

NUM_CHANNELS = 64


def _channel_key(i: int) -> str:
    return f"channel{i:02d}"


def list_configs() -> list[str]:
    return sorted(p.name for p in CONFIGS_DIR.glob("*.json"))


def load_config(filename: str) -> dict:
    path = CONFIGS_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"{filename} not found")
    with open(path) as f:
        return json.load(f)


def save_config(filename: str, data: dict, backup: bool = True) -> str:
    path = CONFIGS_DIR / filename
    if backup and path.exists():
        stem = re.sub(r"\.json$", "", filename)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy(path, CONFIGS_DIR / f"{stem}_{stamp}.json")
    with open(path, "w") as f:
        json.dump(data, f, indent=4)
    return filename


def default_channel() -> dict:
    return {"sc": 0, "sd": 31, "sl": 0, "sm": 0, "smx": 0,
            "st": 0, "sth": 0, "sz06b": 0, "sz08b": 0, "sz10b": 0}


def default_vmm(vmm_index: int) -> dict:
    d: dict = {"vmm": vmm_index, "description": ""}
    for i in range(NUM_CHANNELS):
        d[_channel_key(i)] = default_channel()
    return d


def default_hybrid(hybrid_index: int) -> dict:
    return {
        "hybrid": hybrid_index,
        "description": "",
        "TP_disable": 0, "TP_pol": 0, "TP_skew": 0, "TP_width": 0,
        "vmm0": default_vmm(0),
        "vmm1": default_vmm(1),
    }


def default_fec(fec_index: int) -> dict:
    return {
        "fec": fec_index, "fen": 0, "description": "",
        "ip_fec": f"10.0.0.{2 + fec_index}",
        "ip_daq": "10.0.0.3",
        "debug_data_format": 0,
        "latency_reset": 47, "latency_data_max": 4087, "latency_data_error": 0,
        "tp_latency": 65, "tp_number": 1,
        "tp_offset": 1000, "tp_offset_first": 0,
        "ring": 0,
        "hybrids": [default_hybrid(0)],
    }
