"""
Files of a run:

    <data folder>/<run type>/Run_0033/run.json      settings, result and statistics
                                     config.json    configuration that was used
                                     run.log
                                     SubRun_000/Run_0033_SubRun_000_20261212-201500.pcapng
"""
import json
import re
from pathlib import Path

from core.settings import settings

_RUN_DIR = re.compile(r"Run_(\d+)")


def run_dirs() -> dict[int, Path]:
    found = {}
    if settings.data_dir.is_dir():
        for path in settings.data_dir.glob("*/Run_*"):
            if path.is_dir() and (m := _RUN_DIR.fullmatch(path.name)):
                found[int(m[1])] = path
    return dict(sorted(found.items()))


def next_run_number() -> int:
    return max(run_dirs(), default=0) + 1


def create_run(number: int, run_type: str) -> Path:
    """Make the folder of a new run. Run numbers are unique over all run types."""
    if number in run_dirs():
        raise FileExistsError(f"Run {number} exists already")
    path = settings.data_dir / run_type / f"Run_{number:04d}"
    path.mkdir(parents=True)
    return path


def write_json(path: Path, data: dict):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)


def read_info(run_dir: Path) -> dict | None:
    try:
        return json.loads((run_dir / "run.json").read_text())
    except (OSError, ValueError):
        return None


def list_runs(limit: int = 500) -> list[dict]:
    """Newest first."""
    runs = []
    for number, path in reversed(list(run_dirs().items())[-limit:]):
        info = read_info(path) or {"run": number, "run_type": path.parent.name, "status": "unreadable"}
        runs.append(info | {"folder": str(path)})
    return runs
