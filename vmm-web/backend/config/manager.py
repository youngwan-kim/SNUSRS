"""Config file management — reads/writes the existing vmmsc JSON format."""
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from core.settings import settings


def _path(filename: str) -> Path:
    """Path of a config file. Only plain *.json names inside the config folder are accepted."""
    if not re.fullmatch(r"[^/\\\x00]+\.json", filename) or filename.startswith("."):
        raise ValueError(f"Invalid config file name: {filename!r}")
    return settings.config_dir / filename


def list_configs() -> list[str]:
    return sorted(p.name for p in settings.config_dir.glob("*.json"))


def load_config(filename: str) -> dict:
    path = _path(filename)
    if not path.exists():
        raise FileNotFoundError(f"{filename} not found")
    with open(path) as f:
        return json.load(f)


def save_config(filename: str, data: dict, backup: bool = True) -> str:
    path = _path(filename)
    if backup and path.exists():
        stem = re.sub(r"\.json$", "", filename)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy(path, settings.config_dir / f"{stem}_{stamp}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")          # never leave a half-written config behind
    tmp.write_text(json.dumps(data, indent=4))
    tmp.replace(path)
    return filename

