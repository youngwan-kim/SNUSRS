"""
Histograms saved with each subrun, and the reference histograms.

After each subrun the monitor histograms are written to SubRun_NNN/histograms.npz. They are the sums
since the start of the run, so the last file holds the whole run, and one subrun is the difference
between its file and the one before.
"""
import json
import threading
import time
from collections import OrderedDict
from pathlib import Path

import numpy as np

from acquisition.monitor import Histograms
from core.settings import settings
from core.state import DaqError
from run import store

FILE = "histograms.npz"
CACHE = 4               # histogram sets kept in memory, about 11 MB per FEC each


def save(arrays: dict, path: Path):
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        np.savez_compressed(f, **arrays)
    tmp.replace(path)


def _read(path: Path) -> dict:
    try:
        with np.load(path, allow_pickle=False) as data:
            return {k: data[k] for k in data.files}
    except (OSError, ValueError, KeyError) as exc:
        raise DaqError(f"Cannot read {path.name}: {exc}") from None


class _Cache:
    def __init__(self):
        self._items: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key, make):
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
        value = make()
        with self._lock:
            self._items[key] = value
            while len(self._items) > CACHE:
                self._items.popitem(last=False)
        return value

    def clear(self):
        with self._lock:
            self._items.clear()


cache = _Cache()


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        raise DaqError(f"{path.parent.name}/{path.name} is missing") from None


def run_folder(number: int) -> tuple[Path, dict]:
    path = store.run_dirs().get(number)
    info = store.read_info(path) if path else None
    if info is None:
        raise DaqError(f"Run {number} not found")
    return path, info


def run_config(number: int) -> dict:
    path, _ = run_folder(number)
    try:
        return json.loads((path / "config.json").read_text())
    except (OSError, ValueError) as exc:
        raise DaqError(f"Cannot read the configuration of run {number}: {exc}") from None


def run_histograms(number: int, subrun: int | None = None) -> tuple[Histograms, dict]:
    """The histograms of a whole run or of one subrun, and a description of the source."""
    folder, info = run_folder(number)
    saved = [s for s in info.get("subruns", []) if s.get("histograms")]
    if not saved:
        raise DaqError(f"Run {number} has no saved histograms")
    if subrun is None:
        last = saved[-1]
        complete = last is info["subruns"][-1]
        label = f"Run {number}" + ("" if complete else f" up to subrun {last['subrun']}")
        path, base, start, stop = folder / last["histograms"], None, info.get("start"), last.get("end")
    else:
        entries = {s["subrun"]: s for s in info.get("subruns", [])}
        entry = entries.get(subrun)
        if not entry or not entry.get("histograms"):
            raise DaqError(f"Run {number} has no saved histograms for subrun {subrun}")
        before = entries.get(subrun - 1)
        if subrun and not (before and before.get("histograms")):
            raise DaqError(f"Run {number}: subrun {subrun - 1} has no histograms, so subrun {subrun} "
                           "cannot be separated from it")
        label = f"Run {number} subrun {subrun}"
        path, start, stop = folder / entry["histograms"], entry.get("start"), entry.get("end")
        base = folder / before["histograms"] if subrun else None
    key = (str(path), _mtime(path), str(base), base and _mtime(base))

    def make():
        return Histograms.from_export(_read(path), _read(base) if base else None, start, stop)

    source = {"kind": "run", "run": number, "subrun": subrun, "label": label,
              "run_type": info.get("run_type"), "start": start, "end": stop}
    return cache.get(key, make), source


class Reference:
    """A histogram set to compare the live one with; a copy, so it survives deleting the run."""

    def __init__(self):
        self.info: dict | None = None

    @property
    def folder(self) -> Path:
        return settings.data_dir / "reference"

    def load(self):
        try:
            self.info = json.loads((self.folder / "reference.json").read_text())
            _mtime(self.folder / FILE)
        except (OSError, ValueError, DaqError):
            self.info = None

    def set(self, hist: Histograms, source: dict):
        if not hist.total_hits:
            raise DaqError("These histograms have no hits")
        self.folder.mkdir(parents=True, exist_ok=True)
        save(hist.export(), self.folder / FILE)
        summary = hist.summary()
        self.info = {**{k: source.get(k) for k in ("kind", "run", "subrun", "label", "run_type")},
                     "time": time.time(), "hits": summary["total_hits"], "elapsed_s": summary["elapsed_s"]}
        store.write_json(self.folder / "reference.json", self.info)

    def clear(self):
        for name in (FILE, "reference.json"):
            (self.folder / name).unlink(missing_ok=True)
        self.info = None

    def histograms(self) -> tuple[Histograms, dict]:
        if self.info is None:
            raise DaqError("No reference histograms are set")
        path = self.folder / FILE
        hist = cache.get(("reference", str(path), _mtime(path)), lambda: Histograms.from_export(_read(path)))
        return hist, {**self.info, "kind": "reference"}

    def public(self) -> dict | None:
        return self.info


reference = Reference()
