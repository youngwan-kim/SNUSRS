"""
Runs of vmm-web, and their conversions.

A run of vmm-web is a folder with run.json and one folder per subrun:

    Run_0033/run.json
             SubRun_000/Run_0033_SubRun_000_<time>.pcapng
             SubRun_001/…

Its conversion is a folder with one conversion folder (see convert.py) per subrun:

    Run_0033/reco/Run_0033_20261221-140000/SubRun_000/…root
                                           SubRun_001/…root
"""
import json
from pathlib import Path

CAPTURES = (".pcapng", ".pcap")


def subruns(folder) -> list[Path]:
    """The capture of every subrun, in order; empty if the folder is not a run of vmm-web."""
    folder = Path(folder).expanduser()
    if not (folder / "run.json").is_file():
        return []
    found = []
    for sub in sorted(folder.glob("SubRun_*")):
        files = sorted(f for f in sub.iterdir() if f.suffix in CAPTURES and f.is_file()) if sub.is_dir() else []
        found += files[:1]
    return found


def is_run(path) -> bool:
    return Path(path).expanduser().is_dir() and bool(subruns(path))


def first_capture(path) -> Path:
    """A capture itself, or the capture of the first subrun of a run."""
    found = subruns(path) if Path(path).expanduser().is_dir() else []
    return found[0] if found else Path(path).expanduser()


def describe(folder) -> dict:
    """What the file list shows of a run."""
    folder = Path(folder).expanduser()
    try:
        info = json.loads((folder / "run.json").read_text())
    except (OSError, ValueError):
        info = {}
    return {"name": folder.name, "subruns": len(subruns(folder)), "type": info.get("run_type"),
            "comment": info.get("comment") or ""}


def result_parts(folder) -> list[Path]:
    """The subrun folders of a run conversion that have a ROOT file; empty if it is none."""
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        return []
    return [sub for sub in sorted(folder.glob("SubRun_*")) if sub.is_dir() and any(sub.glob("*.root"))]
