"""
Plots of the ROOT files of convertFile, read with uproot.

Works on the trees, not on the histograms that vmm-sdat puts in the same file. The geometry comes from the
project next to the ROOT file, if there is one.
"""
import json
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import uproot

from vmmreco import fit
from vmmreco import runs
from vmmreco.project import SUFFIX

POSITIONS = {"": "Centre of mass", "_utpc": "µTPC (latest time)", "_charge2": "Charge squared", "_algo": "pos_algo"}
MAX_ENTRIES = 5_000_000
MAX_BINS = 256
KEEP_OPEN = 8               # results kept in memory
MIN_CELL = 50               # clusters for a cell of the gain map
MIN_STRIP = 20              # clusters on a strip for its share of matched ones


class ResultError(ValueError):
    """Shown to the user."""


@dataclass
class Result:
    path: Path
    entries: dict                                       # tree → number of entries
    project: dict | None
    partial: bool
    _columns: dict = field(default_factory=dict)
    _rows: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def column(self, tree: str, name: str) -> np.ndarray | None:
        with self._lock:
            if (tree, name) not in self._columns:
                with uproot.open(self.path) as f:
                    branch = _branches(f[tree]).get(name) if tree in self.entries else None
                    self._columns[tree, name] = None if branch is None else \
                        branch.array(library="np", entry_stop=MAX_ENTRIES)
            return self._columns[tree, name]

    parts: list = field(default_factory=list)            # the subruns of a run conversion, see Combined

    def locate(self, entry: int) -> tuple[Path, int]:
        """File and entry in it of an entry of clusters_detector."""
        return self.path, entry

    def detectors(self) -> list[int]:
        found = [self.column(tree, "det") for tree in ("clusters_detector", "clusters_plane", "hits")]
        return sorted({int(d) for column in found if column is not None for d in np.unique(column)})

    def is_pads(self, detector: int) -> bool:
        for d in (self.project or {}).get("geometry", {}).get("detectors", []):
            if d["id"] == detector:
                return d["kind"] == "pads"
        # without project: vmm-sdat fills both planes of pad clusters with the same charge
        here = self.of(detector, "clusters_detector", "adc0", "adc1")
        return here is not None and len(here[0]) > 0 and bool((here[0] == here[1]).all())

    def of(self, detector: int, tree: str, *names) -> list[np.ndarray] | None:
        """Columns for one detector; None if one is missing."""
        columns = [self.column(tree, name) for name in names]
        if tree not in self.entries or any(c is None for c in columns):
            return None
        rows = self.rows(detector) if tree == "clusters_detector" else self.column(tree, "det") == detector
        return [c[rows] for c in columns]

    def rows(self, detector: int) -> np.ndarray:
        """Entries of clusters_detector. vmm-sdat writes every cluster of pads twice (once for x, once for y):
        the copies are left out."""
        if detector not in self._rows:
            rows = np.flatnonzero(self.column("clusters_detector", "det") == detector)
            values = np.stack([self.column("clusters_detector", name)[rows].astype(float)
                               for name in ("time0", "pos0", "pos1", "adc0")])
            order = np.lexsort(values)                          # stable: the first of equal ones comes first
            new = np.ones(len(rows), bool)
            new[1:] = (values[:, order[1:]] != values[:, order[:-1]]).any(axis=0)
            if new.sum() < 0.6 * len(rows):                     # half, apart from a cluster at the end of the file
                rows = np.sort(rows[order[new]])
            self._rows[detector] = rows
        return self._rows[detector]


@dataclass
class Combined(Result):
    """All subruns of a run conversion as one: the columns of the parts one after the other."""

    def column(self, tree: str, name: str) -> np.ndarray | None:
        with self._lock:
            if (tree, name) not in self._columns:
                found = []
                for p in self.parts:
                    if (f := p.column(tree, name)) is not None:
                        found.append(f)
                    p._columns.pop((tree, name), None)          # kept once, here
                self._columns[tree, name] = np.concatenate(found) if found else None
            return self._columns[tree, name]

    def locate(self, entry: int) -> tuple[Path, int]:
        for part in self.parts:
            here = min(part.entries.get("clusters_detector", 0), MAX_ENTRIES)
            if entry < here:
                return part.path, entry
            entry -= here
        raise ResultError("There is no such cluster")


def _branches(tree) -> dict:
    return {b.name.split("/")[-1].split(".")[-1]: b for b in tree.itervalues(recursive=True)}


_open: OrderedDict[tuple, Result] = OrderedDict()
_opening = threading.Lock()


def open_result(path) -> Result:
    """A ROOT file, the folder of a conversion, or that of a run's conversion (all subruns together).
    Kept in memory, as long as it does not change."""
    path = Path(path).expanduser()
    if path.is_dir() and (parts := runs.result_parts(path)):
        return _combined(path, parts)
    if path.is_dir():
        found = sorted(path.glob("*.root"))
        if not found:
            raise ResultError(f"There is no ROOT file in {path}")
        path = found[-1]
    try:
        stat = path.stat()
    except OSError as exc:
        raise ResultError(f"Cannot read {path}: {exc.strerror}") from None
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    with _opening:
        if key not in _open:
            _open[key] = _read(path)
            while len(_open) > KEEP_OPEN:
                _open.popitem(last=False)
        _open.move_to_end(key)
        return _open[key]


def _combined(folder: Path, parts: list[Path]) -> Combined:
    opened = [open_result(p) for p in parts]
    key = (str(folder), *((str(r.path), r.path.stat().st_mtime_ns) for r in opened))
    with _opening:
        if key not in _open:
            entries = {}
            for r in opened:
                for tree, n in r.entries.items():
                    entries[tree] = entries.get(tree, 0) + n
            _open[key] = Combined(folder, entries, opened[0].project, any(r.partial for r in opened), parts=opened)
            while len(_open) > KEEP_OPEN:
                _open.popitem(last=False)
        _open.move_to_end(key)
        return _open[key]


def _read(path: Path) -> Result:
    try:
        with uproot.open(path) as f:
            kinds = f.classnames(cycle=False)
            entries = {name: f[name].num_entries for name in ("hits", "clusters_plane", "clusters_detector")
                       if kinds.get(name) == "TTree"}
    except Exception as exc:            # uproot has no common exception for damaged files
        raise ResultError(f"{path.name} is not a readable ROOT file ({type(exc).__name__})") from None
    if not entries:
        raise ResultError(f"{path.name} has no trees of vmm-sdat")
    try:
        project = json.loads((path.parent / f"project{SUFFIX}").read_text())
    except (OSError, ValueError):
        project = None
    return Result(path, entries, project, max(entries.values()) > MAX_ENTRIES)


# ── plots ────────────────────────────────────────────────────────────────────
#
# A plot has the same binning for every file, so that they can be compared:
#     {"name", "title", "kind": "hist" | "map", "x": {"title", "low", "step", "bins"}, ("y",) "counts": [per file]}
# The counts of a map are rows along y.

def _edges(low, high, bins):
    return {"low": float(low), "step": float((high - low) / bins), "bins": int(bins)}


def _strips(values) -> dict:
    """One bin for each strip, or for several strips on long planes."""
    high = max([int(np.ceil(v.max())) for v in values if len(v)] or [0]) + 1
    step = -(-high // MAX_BINS)
    bins = -(-high // step)
    return {"low": -0.5, "step": float(step), "bins": bins}


def _until(values, quantile=0.995, bins=100) -> dict:
    """From 0, without the last few entries; they are counted as left out."""
    tops = [np.quantile(v, quantile) for v in values if len(v)]
    return _edges(0, max([*tops, 1]) * 1.05, bins)


def _bin(values, axis):
    index = np.floor((values - axis["low"]) / axis["step"])
    return index, np.isfinite(values) & (index >= 0) & (index < axis["bins"])


def _hist(name, title, values, axis, label) -> dict:
    counts, out = [], []
    for v in values:
        index, inside = _bin(v, axis)
        counts.append(np.bincount(index[inside].astype(int), minlength=axis["bins"]).tolist())
        out.append(int((~inside).sum()))
    return {"name": name, "title": title, "kind": "hist", "x": {**axis, "title": label}, "counts": counts, "outside": out,
            "mean": [float(np.mean(v)) if len(v) else None for v in values],
            "median": [float(np.median(v)) if len(v) else None for v in values]}


def _map(name, title, xs, ys, x, y, labels) -> dict:
    counts, out = [], []
    for a, b in zip(xs, ys):
        (i, good), (j, fine) = _bin(a, x), _bin(b, y)
        inside = good & fine
        counts.append(np.bincount((j * x["bins"] + i)[inside].astype(int), minlength=x["bins"] * y["bins"])
                      .reshape(y["bins"], x["bins"]).tolist())
        out.append(int((~inside).sum()))
    return {"name": name, "title": title, "kind": "map", "x": {**x, "title": labels[0]}, "y": {**y, "title": labels[1]},
            "counts": counts, "outside": out}


def _size(results: list[Result], detector: int, xs, ys) -> list[int]:
    """Strips or pads in x and y: from the geometry of the project, else up to the last position with a cluster."""
    for r in results:
        for d in (r.project or {}).get("geometry", {}).get("detectors", []):
            if d["id"] == detector and len(d["size"]) >= 2 and min(d["size"][:2]) > 0:
                return list(d["size"][:2])
    return [max([int(np.ceil(v.max())) + 1 for v in values if len(v)] or [1]) for values in (xs, ys)]


def _uniformity(xs, ys, charges, fits, size, cells: int, unit: str) -> dict:
    """Median charge of the clusters in the main peak, in cells × cells parts of the area. Cells with fewer than
    MIN_CELL clusters have none. The spread is the RMS of the cells over their mean."""
    x, y = _edges(-0.5, size[0] - 0.5, cells), _edges(-0.5, size[1] - 0.5, cells)
    values, counts, spreads = [], [], []
    for a, b, q, found in zip(xs, ys, charges, fits):
        keep = np.abs(q - found["mean"]) <= 2 * found["sigma"] if found else np.ones(len(q), bool)
        (i, good), (j, fine) = _bin(a[keep], x), _bin(b[keep], y)
        inside = good & fine
        cell, charge = (j * cells + i)[inside].astype(int), q[keep][inside]
        n = np.bincount(cell, minlength=cells * cells)
        median = np.full(cells * cells, np.nan)
        order = np.lexsort((charge, cell))
        starts = np.concatenate([[0], np.cumsum(n)])
        for c in np.flatnonzero(n >= MIN_CELL):
            median[c] = np.median(charge[order[starts[c]:starts[c + 1]]])
        good_cells = median[np.isfinite(median)]
        spreads.append(float(good_cells.std() / good_cells.mean()) if len(good_cells) > 1 and good_cells.mean() else None)
        values.append([[None if not np.isfinite(v) else float(v) for v in row] for row in median.reshape(cells, cells)])
        counts.append(n.reshape(cells, cells).tolist())
    return {"name": "gain", "title": "Gain uniformity", "kind": "values", "x": {**x, "title": f"x ({unit})"},
            "y": {**y, "title": f"y ({unit})"}, "values": values, "counts": counts, "spread": spreads,
            "unit": "median ADC", "min": MIN_CELL, "peak": any(fits)}


def _matching(plane_columns, names, unit) -> list[dict]:
    """Share of the clusters of each plane, per strip, that have a partner in the other plane."""
    made = []
    plane, place, matched = plane_columns
    for p in (0, 1):
        on = [(v[q == p].astype(float), m[q == p].astype(bool)) for v, q, m in zip(place, plane, matched)]
        if not any(len(v) for v, _ in on):
            continue
        axis = _strips([v for v, _ in on])
        shares, overall = [], []
        for v, m in on:
            index, inside = _bin(v, axis)
            total = np.bincount(index[inside].astype(int), minlength=axis["bins"])
            good = np.bincount(index[inside].astype(int), weights=m[inside], minlength=axis["bins"])
            shares.append([float(100 * g / t) if t >= MIN_STRIP else None for g, t in zip(good, total)])
            overall.append(float(100 * m.mean()) if len(m) else None)
        made.append({"name": f"matching{p}", "title": f"Matched with the other plane, {names[p]}", "kind": "share",
                     "x": {**axis, "title": unit}, "counts": shares, "outside": [0] * len(on), "mean": overall,
                     "median": [None] * len(on), "min": MIN_STRIP})
    return made


def plots(results: list[Result], detector: int, position: str = "", fe55: bool = False,
          fit_range: tuple | None = None, cells: int = 8) -> dict:
    """All plots of a detector for one file, or two to compare. fe55: look for the escape peak too;
    fit_range: (low, high) in ADC for the fit of the main peak, else around the highest peak; cells: of the gain map."""
    if position not in POSITIONS:
        raise ResultError(f"There is no position {position}")
    present = sorted({d for r in results for d in r.detectors()})
    if detector not in present:
        raise ResultError(f"There are no data of detector {detector}")
    if len({r.is_pads(detector) for r in results if detector in r.detectors()}) > 1:
        raise ResultError(f"Detector {detector} has strips in one file and pads in the other")
    pads = next(r for r in results if detector in r.detectors()).is_pads(detector)
    unit, names = ("pad", ("x", "y")) if pads else ("strip", ("x", "y", "third plane"))

    def get(tree, *columns):
        """Per column: an array for each file; None if no file has them."""
        found = [r.of(detector, tree, *columns) for r in results]
        if all(f is None for f in found):
            return None
        return [[f[i] if f else np.empty(0) for f in found] for i in range(len(columns))]
    made, hits = [], get("hits", "plane", "pos", "adc")

    both = get("clusters_detector", f"pos0{position}", f"pos1{position}", f"time0{position}", f"time1{position}",
               "size0", "size1", "adc0", "adc1")
    if both:
        x, y, t0, t1, size0, size1, adc0, adc1 = [[v.astype(float) for v in column] for column in both]
        made.append(_map("map", "Clusters", x, y, _strips(x), _strips(y), (f"x ({unit})", f"y ({unit})")))
        sizes, charges = [size0, size1], [adc0] if pads else [adc0, adc1]
        third = get("clusters_detector", "size2", "adc2")
        if third and not pads and any(len(v) and v.any() for v in third[0]):
            sizes.append(third[0])
            charges.append(third[1])
        for p, size in enumerate(sizes):
            axis = {"low": 0.5, "step": 1.0, "bins": int(min(max([np.quantile(v, 0.999) for v in size if len(v)] or [1]) + 1, 60))}
            made.append(_hist(f"size{p}", f"Cluster size, {names[p]}", size, axis, f"{unit}s"))
        for p, charge in enumerate(charges):
            made.append(_hist(f"charge{p}", "Cluster charge" + ("" if pads else f", {names[p]}"), charge, _until(charge), "ADC"))
        total = adc0 if pads else [a + b for a, b in zip(adc0, adc1)]
        axis = _until(total, bins=120)
        energy = _hist("energy", "Energy spectrum" + ("" if pads else " (charge x + y)"), total, axis, "ADC")
        centres = axis["low"] + (np.arange(axis["bins"]) + 0.5) * axis["step"]
        low, high = fit_range or (None, None)
        energy["fit"] = [(fit.fe55 if fe55 else fit.fit_peak)(centres, np.array(c), low, high) for c in energy["counts"]]
        energy["fe55"] = fe55
        made.append(energy)
        made.append(_uniformity(x, y, total, energy["fit"], _size(results, detector, x, y), cells, unit))
        if not pads:
            most = _until([np.maximum(a, b) for a, b in zip(adc0, adc1)], bins=80)
            made.append(_map("charges", "Charge in x and y", adc0, adc1, most, most, ("x (ADC)", "y (ADC)")))
            share = [a / np.maximum(a + b, 1) for a, b in zip(adc0, adc1)]
            made.append(_hist("sharing", "Charge sharing", share, _edges(0, 1.0001, 50), "x / (x + y)"))
            delta = [a - b for a, b in zip(t0, t1)]
            width = max([np.quantile(np.abs(v), 0.999) for v in delta if len(v)] + [10]) * 1.05
            made.append(_hist("delta", "Time between the planes", delta, _edges(-width, width, 100), "x − y (ns)"))
        # since the first cluster; a stray time (hits before the first time marker) must not stretch the axis
        start = [np.quantile(t, 0.001) if len(t) else 0 for t in t0]
        since = [(t - s) / 1e9 for t, s in zip(t0, start)]
        end = max([np.quantile(v, 0.999) for v in since if len(v)] + [1e-6])
        made.append(_hist("time", "Clusters during the run", since, _edges(0, end * 1.002, 100), "time (s)"))
    each_plane = get("clusters_plane", "plane", f"pos{position}", "plane_coincidence")
    if each_plane and not pads:
        made += _matching(each_plane, names, unit)
    if hits:
        plane, place, _ = hits
        for p in range(2 if pads else 3):
            on = [v[q == p].astype(float) for v, q in zip(place, plane)]
            if any(len(v) for v in on):
                made.append(_hist(f"hits{p}", f"Hits, {names[p]}", on, _strips(on), unit))

    files = []
    for n, r in enumerate(results):
        each = r.of(detector, "clusters_plane", "plane", "plane_coincidence")
        files.append({
            "hits": None if not hits else int(((hits[0][n] == 0) if pads else np.ones(len(hits[0][n]))).sum()),
            "clusters": len(both[0][n]) if both else None,
            "copies": bool(both and len(both[0][n]) and len(r.rows(detector)) < (r.column("clusters_detector", "det") == detector).sum()),
            "matched": None if each is None else [
                {"plane": int(p), "clusters": int((each[0] == p).sum()), "matched": float(each[1][each[0] == p].mean())}
                for p in np.unique(each[0])]})
    return {"pads": pads, "detectors": present, "plots": made, "files": files}


def cluster(result: Result, detector: int, number: int = 0, near: list[float] | None = None, position: str = "") -> dict:
    """One cluster with its strips. Number counts the clusters of the detector; near = [x, y] takes the next one
    from that number on whose position is within half a strip, else the closest of all."""
    if position not in POSITIONS:
        raise ResultError(f"There is no position {position}")
    rows = result.rows(detector) if "clusters_detector" in result.entries else []
    if not len(rows):
        raise ResultError(f"The file has no clusters of detector {detector}")
    if near is not None:
        x, y = result.of(detector, "clusters_detector", f"pos0{position}", f"pos1{position}")
        far = np.maximum(np.abs(x - near[0]), np.abs(y - near[1]))
        close = np.flatnonzero(far <= 0.5)
        number = int(close[np.searchsorted(close, number) % len(close)]) if len(close) else int(np.argmin(far))
    number = min(max(number, 0), len(rows) - 1)
    pads = result.is_pads(detector)
    file, entry = result.locate(int(rows[number]))
    with uproot.open(file) as f:
        branches = _branches(f["clusters_detector"])

        def one(name):
            return branches[name].array(library="np", entry_start=entry, entry_stop=entry + 1)[0]
        start = float(one("time0"))
        planes = []
        for p in range(3):
            if f"strips{p}" not in branches or (pads and p):
                continue
            where = [float(v) for v in one(f"strips{p}")]
            if where:
                planes.append({"plane": p, "strips": where, "adcs": [float(v) for v in one(f"adcs{p}")],
                               "times": [float(v) - start for v in one(f"times{p}")],
                               "other": [float(v) for v in one("strips1")] if pads else None,
                               "position": float(one(f"pos{p}{position}"))})
        centre = [float(one(f"pos{p}{position}")) for p in (0, 1)]
    return {"number": number, "clusters": len(rows), "pads": pads, "time": start / 1e9, "planes": planes, "position": centre}
