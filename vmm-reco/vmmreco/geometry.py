"""
Detector geometry: which strip or pad each VMM channel reads.

A geometry is a plain dictionary, the same in Python, in the interface and in project files:

    {"detectors": [{"id": 1, "kind": "strips", "size": [256, 256]},     strips in plane 0, 1 (, 2)
                   {"id": 2, "kind": "pads", "size": [8, 8]}],          pads in x, y
     "vmms": [{"fec": 2, "vmm": 0, "detector": [64 numbers], "plane": [64 numbers],
               "id0": [64 numbers], "id1": [64 numbers] or None}]}

id0 is the strip, or the x index of the pad; id1 the y index of the pad. -1: not connected.
Channel 0 comes first in every list. Files are those of vmm-sdat (convertFile -geo).
"""
import copy
import os
import json
from pathlib import Path

N_CH = 64
MAX_STRIPS = 65535


class GeometryError(ValueError):
    """Shown to the user."""


def empty() -> dict:
    return {"detectors": [], "vmms": []}


def key(entry: dict) -> str:
    """Name of a VMM, e.g. "2.5" for FEC 2, VMM 5, as in vmm-web."""
    return f"{entry['fec']}.{entry['vmm']}"


def find_vmm(geometry: dict, name: str) -> dict:
    for entry in geometry["vmms"]:
        if key(entry) == name:
            return entry
    raise GeometryError(f"VMM {name} is not mapped")


def find_detector(geometry: dict, number: int) -> dict:
    for detector in geometry["detectors"]:
        if detector["id"] == number:
            return detector
    raise GeometryError(f"There is no detector {number}")


def parse_vmm(name: str) -> tuple[int, int]:
    try:
        fec, vmm = (int(x) for x in str(name).split("."))
    except ValueError:
        raise GeometryError(f"{name}: write a VMM as FEC.VMM, e.g. 2.5") from None
    if not (1 <= fec <= 15 and 0 <= vmm <= 15):
        raise GeometryError(f"{name}: FEC 1–15, VMM 0–15")
    return fec, vmm


def validate(geometry: dict) -> dict:
    """Raise GeometryError if this is not a geometry at all. Mistakes in the mapping: see checks()."""
    def integers(values, n):
        return isinstance(values, list) and len(values) == n and all(type(v) is int for v in values)
    try:
        for d in geometry["detectors"]:
            sizes = (1, 2, 3) if d["kind"] == "strips" else (2,)
            if type(d["id"]) is not int or d["kind"] not in ("strips", "pads") or len(d["size"]) not in sizes \
                    or not all(type(n) is int and 0 <= n <= MAX_STRIPS for n in d["size"]):
                raise GeometryError("Wrong detector in the geometry")
            if d["kind"] == "pads" and d["size"][0] * d["size"][1] > 1_000_000:
                raise GeometryError("More than a million pads")
        numbers = {d["id"] for d in geometry["detectors"]}
        if len(numbers) != len(geometry["detectors"]):
            raise GeometryError("A detector number appears twice")
        names = [key(e) for e in geometry["vmms"]]
        if len(set(names)) != len(names):
            raise GeometryError("A VMM appears twice")
        for e in geometry["vmms"]:
            lists = [e["detector"], e["plane"], e["id0"]] + ([e["id1"]] if e["id1"] is not None else [])
            if type(e["fec"]) is not int or type(e["vmm"]) is not int \
                    or not all(integers(values, N_CH) for values in lists):
                raise GeometryError(f"VMM {key(e)}: every list needs {N_CH} whole numbers")
            if not set(e["detector"]) <= numbers:
                raise GeometryError(f"VMM {key(e)} belongs to a detector that is not defined")
    except (KeyError, TypeError, AttributeError, IndexError):
        raise GeometryError("This is not a geometry") from None
    return geometry


# ── vmm-sdat files ───────────────────────────────────────────────────────────

def load(path) -> tuple[dict, list[str]]:
    """Geometry of a vmm-sdat file, and what was strange in it."""
    path = Path(path).expanduser()
    try:
        root = json.loads(path.read_text())
    except OSError as exc:
        raise GeometryError(f"Cannot read {path}: {exc.strerror}") from None
    except ValueError as exc:
        raise GeometryError(f"{path.name} is not valid JSON: {exc}") from None
    return from_sdat(root, path.name)


def from_sdat(root, name="the file") -> tuple[dict, list[str]]:
    if not isinstance(root, dict):
        raise GeometryError(f"{name} is not a geometry file")
    entries, flexible = root.get("vmm_geometry"), False
    if not entries:
        entries, flexible = root.get("flexible_geometry"), True
    if not entries or not isinstance(entries, list):
        raise GeometryError(f"{name} has neither vmm_geometry nor flexible_geometry")

    notes, vmms, pads = [], {}, set()
    for entry in entries:
        try:
            fec, vmm = entry["fec"], entry["vmm"]
            if type(fec) is not int or type(vmm) is not int:
                raise GeometryError(f"{name}: fec and vmm must be whole numbers")
            if flexible:
                detector, plane, id0, id1 = entry["detector"], entry["plane"], entry["pos"], None
            else:
                detector, plane = [entry["detector"]] * N_CH, [entry["plane"]] * N_CH
                id0, id1 = entry["id0"], entry.get("id1") or None
        except (KeyError, TypeError):
            raise GeometryError(f"{name}: an entry lacks fec, vmm, detector, plane or the positions") from None
        for values in (detector, plane, id0, id1):
            if values is not None and (not isinstance(values, list) or len(values) != N_CH
                                       or not all(type(v) is int for v in values)):
                raise GeometryError(f"{name}: FEC {fec} VMM {vmm}: every list needs {N_CH} whole numbers")
        new = {"fec": fec, "vmm": vmm, "detector": list(detector), "plane": list(plane),
               "id0": [max(v, -1) for v in id0], "id1": None if id1 is None else [max(v, -1) for v in id1]}
        if -1 in new["detector"]:
            real = next((d for d in new["detector"] if d >= 0), None)
            if real is None:
                notes.append(f"VMM {key(new)} has no detector and was left out")
                continue
            notes.append(f"VMM {key(new)}: detector −1 would become detector 255 in convertFile; "
                         "these channels are now not connected")
            for ch, d in enumerate(new["detector"]):
                if d < 0:
                    new["detector"][ch], new["id0"][ch] = real, -1
                    new["plane"][ch] = max(new["plane"][ch], 0)
        if key(new) in vmms:
            notes.append(f"VMM {key(new)} appears more than once; as in convertFile, only the last entry counts")
        if id1 is not None:
            pads.add(new["detector"][0])
        vmms[key(new)] = new

    geometry = {"detectors": [], "vmms": list(vmms.values())}
    for e in geometry["vmms"]:
        for number in dict.fromkeys(e["detector"]):
            if all(d["id"] != number for d in geometry["detectors"]):
                geometry["detectors"].append(
                    {"id": number, "kind": "pads" if number in pads else "strips", "size": [0, 0]})
    for detector in geometry["detectors"]:
        _grow(geometry, detector)
        if detector["kind"] == "strips" and detector["size"][1:] == [0]:
            detector["size"] = detector["size"][:1]
    return validate(geometry), notes


def _grow(geometry: dict, detector: dict):
    """Make the detector large enough for all its channels."""
    size = detector["size"]
    for e in geometry["vmms"]:
        for ch in range(N_CH):
            if e["detector"][ch] != detector["id"] or e["id0"][ch] < 0:
                continue
            if detector["kind"] == "pads":
                size[0] = max(size[0], e["id0"][ch] + 1)
                if e["id1"]:
                    size[1] = max(size[1], e["id1"][ch] + 1)
            else:
                plane = e["plane"][ch]
                if 0 <= plane <= 2:
                    size.extend([0] * (plane + 1 - len(size)))
                    size[plane] = max(size[plane], e["id0"][ch] + 1)


def is_split(entry: dict) -> bool:
    """The VMM reads more than one detector or plane, which needs the flexible format."""
    return len(set(zip(entry["detector"], entry["plane"]))) > 1


def to_sdat(geometry: dict) -> dict:
    """Content of a geometry file for convertFile. flexible_geometry only where it is needed."""
    validate(geometry)
    if any(is_split(e) for e in geometry["vmms"]):
        if any(e["id1"] is not None for e in geometry["vmms"]):
            raise GeometryError("convertFile cannot have pads and a VMM split between planes in one file")
        return {"flexible_geometry": [{"fec": e["fec"], "vmm": e["vmm"], "detector": e["detector"],
                                       "plane": e["plane"], "pos": e["id0"]} for e in geometry["vmms"]]}
    entries = []
    for e in geometry["vmms"]:
        entry = {"detector": e["detector"][0], "plane": e["plane"][0], "fec": e["fec"], "vmm": e["vmm"],
                 "id0": e["id0"]}
        if e["id1"] is not None:
            entry["id1"] = e["id1"]
        entries.append(entry)
    return {"vmm_geometry": entries}


def sdat_text(geometry: dict) -> str:
    """The file as text, with one line for each list."""
    (name, entries), = to_sdat(geometry).items()
    blocks = [",\n".join(f'      "{k}": {json.dumps(v)}' for k, v in e.items()) for e in entries]
    return f'{{\n  "{name}": [\n' + ",\n".join(f"    {{\n{b}\n    }}" for b in blocks) + "\n  ]\n}\n"


def save(geometry: dict, path, overwrite=False) -> Path:
    path = Path(path).expanduser()
    if path.suffix != ".json":
        raise GeometryError("The name of a geometry file must end in .json")
    if not geometry["vmms"]:
        raise GeometryError("No VMM is mapped yet")
    text = sdat_text(geometry)
    try:
        with open(path, "w" if overwrite else "x") as f:
            f.write(text)
    except FileExistsError:
        raise GeometryError(f"{path.name} exists already") from None
    except OSError as exc:
        raise GeometryError(f"Cannot write {path}: {exc.strerror}") from None
    return path


# ── operations ───────────────────────────────────────────────────────────────
# Each takes the geometry and changes it; edit() works on a copy.

def add_detector(g, kind: str, size: list, detector: int | None = None):
    used = {d["id"] for d in g["detectors"]}
    if detector is None:
        detector = next(i for i in range(0, 256) if i not in used)
    if detector in used:
        raise GeometryError(f"Detector {detector} exists already")
    g["detectors"].append({"id": detector, "kind": kind, "size": list(size)})


def remove_detector(g, detector: int):
    g["detectors"].remove(find_detector(g, detector))
    g["vmms"] = [e for e in g["vmms"] if detector not in e["detector"]]


def set_detector(g, detector: int, number: int | None = None, size: list | None = None):
    """Change the number or the size of a detector."""
    d = find_detector(g, detector)
    if size is not None:
        d["size"] = list(size)
    if number is not None and number != detector:
        if any(other["id"] == number for other in g["detectors"]):
            raise GeometryError(f"Detector {number} exists already")
        d["id"] = number
        for e in g["vmms"]:
            e["detector"] = [number if x == detector else x for x in e["detector"]]


def _replace(g, entry: dict):
    for i, e in enumerate(g["vmms"]):
        if key(e) == key(entry):
            g["vmms"][i] = entry
            return
    g["vmms"].append(entry)


def place(g, vmm: str, detector: int, plane: int = 0, start: int = 0, reverse=False, swap=False):
    """Channels 0–63 on 64 strips in a row, from strip start."""
    fec, number = parse_vmm(vmm)
    d = find_detector(g, detector)
    if d["kind"] != "strips":
        raise GeometryError(f"Detector {detector} has pads, not strips")
    if not 0 <= plane < len(d["size"]):
        raise GeometryError(f"Detector {detector} has no plane {plane}")
    if start < 0:
        raise GeometryError("Strips count from 0")
    strips = [start + (N_CH - 1 - ch if reverse else ch) for ch in range(N_CH)]
    if swap:
        strips = [strips[ch ^ 1] for ch in range(N_CH)]
    _replace(g, {"fec": fec, "vmm": number, "detector": [detector] * N_CH, "plane": [plane] * N_CH,
                 "id0": strips, "id1": None})


def place_pads(g, vmm: str, detector: int, x: int = 0, y: int = 0, width: int = 8, height: int = 8,
               order: str = "y"):
    """Channels on a block of width × height pads; order "y": y runs fastest, as in the vmm-sdat example."""
    fec, number = parse_vmm(vmm)
    d = find_detector(g, detector)
    if d["kind"] != "pads":
        raise GeometryError(f"Detector {detector} has strips, not pads")
    if x < 0 or y < 0 or width < 1 or height < 1:
        raise GeometryError("Pads count from 0, and a block has at least one pad")
    id0, id1 = [-1] * N_CH, [-1] * N_CH
    for ch in range(min(N_CH, width * height)):
        i, j = divmod(ch, height) if order == "y" else reversed(divmod(ch, width))
        id0[ch], id1[ch] = x + i, y + j
    _replace(g, {"fec": fec, "vmm": number, "detector": [detector] * N_CH, "plane": [0] * N_CH,
                 "id0": id0, "id1": id1})


def remove(g, vmms: list):
    for name in vmms:
        g["vmms"].remove(find_vmm(g, name))


def _mirror(entries: list, field: str):
    """Mirror the positions within the range that the VMMs cover together, for each plane."""
    places = {}
    for e in entries:
        for ch in range(N_CH):
            if e["id0"][ch] >= 0 and e[field][ch] >= 0:
                places.setdefault((e["detector"][ch], e["plane"][ch]), []).append((e, ch))
    for group in places.values():
        values = [e[field][ch] for e, ch in group]
        total = min(values) + max(values)
        for e, ch in group:
            e[field][ch] = total - e[field][ch]


def reverse(g, vmms: list):
    """Strips: count from the other end. Pads: channel 63 takes the place of channel 0, and so on.
    Several VMMs on strips are reversed as one block."""
    entries = [find_vmm(g, name) for name in vmms]
    _mirror([e for e in entries if e["id1"] is None], "id0")
    for e in entries:
        if e["id1"] is not None:
            e["id0"], e["id1"] = e["id0"][::-1], e["id1"][::-1]


def flip(g, vmms: list, axis: int):
    """Pads: mirror the block in x (axis 0) or y (axis 1)."""
    entries = [find_vmm(g, name) for name in vmms]
    if any(e["id1"] is None for e in entries):
        raise GeometryError("Only pads can be flipped; reverse the strips instead")
    _mirror(entries, "id1" if axis else "id0")


def transpose(g, vmms: list):
    """Pads: exchange x and y within the block, which keeps its lower left corner."""
    for name in vmms:
        e = find_vmm(g, name)
        if e["id1"] is None:
            raise GeometryError("Only pads can be transposed")
        used = [ch for ch in range(N_CH) if e["id0"][ch] >= 0 and e["id1"][ch] >= 0]
        if used:
            x, y = min(e["id0"][ch] for ch in used), min(e["id1"][ch] for ch in used)
            for ch in used:
                e["id0"][ch], e["id1"][ch] = x + e["id1"][ch] - y, y + e["id0"][ch] - x


def swap_odd_even(g, vmms: list):
    """Exchange channels 0 and 1, 2 and 3, and so on."""
    for name in vmms:
        e = find_vmm(g, name)
        for field in ("detector", "plane", "id0", "id1"):
            if e[field] is not None:
                e[field] = [e[field][ch ^ 1] for ch in range(N_CH)]


def exchange(g, a: str, b: str):
    """Two VMMs change places. One of them may be unmapped."""
    names = {key(e) for e in g["vmms"]}
    if not names & {a, b}:
        raise GeometryError(f"Neither {a} nor {b} is mapped")
    new = {a: parse_vmm(b), b: parse_vmm(a)}
    for e in g["vmms"]:
        if key(e) in new:
            e["fec"], e["vmm"] = new[key(e)]


def shift(g, vmms: list, by: int, by1: int = 0):
    """Move by a number of strips, or of pads in x and y."""
    entries = [find_vmm(g, name) for name in vmms]
    for e in entries:
        for field, step in (("id0", by), ("id1", by1)):
            if e[field] is not None:
                moved = [v + step if v >= 0 else -1 for v in e[field]]
                if any(v < 0 <= old for v, old in zip(moved, e[field])):
                    raise GeometryError("That would move strips or pads below 0")
                e[field] = moved


def move(g, vmm: str, detector: int, plane: int = 0, start: int = 0, start1: int = 0):
    """Put a mapped VMM elsewhere, its first strip on start (or its lower left pad on start, start1).
    The order of the channels stays."""
    e, d = find_vmm(g, vmm), find_detector(g, detector)
    if (d["kind"] == "pads") != (e["id1"] is not None):
        raise GeometryError("A VMM cannot be moved between strips and pads; place it anew")
    if is_split(e):
        raise GeometryError(f"VMM {vmm} is split between planes; change its channels one by one")
    if d["kind"] == "strips" and not 0 <= plane < len(d["size"]):
        raise GeometryError(f"Detector {detector} has no plane {plane}")
    if start < 0 or start1 < 0:
        raise GeometryError("Strips and pads count from 0")
    for field, first in (("id0", start), ("id1", start1)):
        used = [v for v in e[field] or [] if v >= 0]
        if used:
            e[field] = [v - min(used) + first if v >= 0 else -1 for v in e[field]]
    e["detector"] = [detector] * N_CH
    if d["kind"] == "strips":
        e["plane"] = [plane] * N_CH


def set_channels(g, vmm: str, channels: dict):
    """{channel: strip}, {channel: [x, y]} for pads, -1 for not connected."""
    e = find_vmm(g, vmm)
    for ch, value in channels.items():
        ch = int(ch)
        values = value if isinstance(value, list) else [value]
        pads = e["id1"] is not None
        if pads and values == [-1]:
            values = [-1, -1]
        if not 0 <= ch < N_CH or len(values) != 1 + pads \
                or not all(type(v) is int and -1 <= v < MAX_STRIPS for v in values):
            raise GeometryError(f"Channel {ch}: give a strip number, two numbers for a pad, or -1")
        e["id0"][ch] = values[0]
        if pads:
            e["id1"][ch] = values[1]


def exchange_planes(g, detector: int):
    """x becomes y. Strips: planes 0 and 1; pads: the two indices."""
    d = find_detector(g, detector)
    if d["kind"] == "strips" and len(d["size"]) == 1:
        d["size"].append(0)
    d["size"][0], d["size"][1] = d["size"][1], d["size"][0]
    for e in g["vmms"]:
        if d["kind"] == "pads":
            if e["detector"][0] == detector:
                e["id0"], e["id1"] = e["id1"], e["id0"]
        else:
            e["plane"] = [{0: 1, 1: 0}.get(p, p) if x == detector else p
                          for p, x in zip(e["plane"], e["detector"])]


OPERATIONS = {f.__name__: f for f in (
    add_detector, remove_detector, set_detector, place, place_pads, remove, reverse, flip, transpose,
    swap_odd_even, exchange, shift, move, set_channels, exchange_planes)}


def edit(geometry: dict, operations: list) -> dict:
    """Apply [{"op": name, ...arguments}] to a copy. Detectors grow when something is put outside."""
    new = copy.deepcopy(validate(geometry))
    for operation in operations:
        arguments = dict(operation)
        function = OPERATIONS.get(arguments.pop("op", None))
        if function is None:
            raise GeometryError("Unknown operation")
        try:
            function(new, **arguments)
        except (TypeError, ValueError, AttributeError) as exc:
            if isinstance(exc, GeometryError):
                raise
            raise GeometryError(f"Wrong arguments for {function.__name__}") from None
        validate(new)
        for detector in new["detectors"]:
            _grow(new, detector)
    return validate(new)


# ── vmm-web ──────────────────────────────────────────────────────────────────

def _list(value, name: str) -> list:
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return []
        try:
            value = json.loads(value)
        except ValueError:
            raise GeometryError(f"{name}: not a list like in convertFile") from None
    if not isinstance(value, list):
        raise GeometryError(f"{name}: not a list like in convertFile")
    return value


def from_strip_map(vmm, axis="", swap: bool = False) -> dict:
    """A strip geometry from the strip map of vmm-web's Live monitor, written like convertFile's old options:
    vmm [[detector, plane, fec, vmm], …] (VMMs of a plane follow each other, 64 strips each),
    axis [[[detector, plane], 1], …] (strips of the plane counted from the other end), swap (gem_swapped)."""
    entries, flips = _list(vmm, "-vmm"), {}
    for item in _list(axis, "-axis"):
        try:
            (det, plane), flip = item
            flips[int(det), int(plane)] = bool(flip)
        except (TypeError, ValueError):
            raise GeometryError("-axis: give [[detector, plane], flip] for every plane") from None
    planes: dict[tuple, list[str]] = {}
    for item in entries:
        if not (isinstance(item, list) and len(item) == 4 and all(type(x) is int for x in item)):
            raise GeometryError("-vmm: give [detector, plane, fec, vmm] for every VMM")
        det, plane, fec, number = item
        if plane not in (0, 1):
            raise GeometryError(f"-vmm: [{det},{plane},{fec},{number}]: the plane is 0 or 1")
        if any(f"{fec}.{number}" in names for names in planes.values()):
            raise GeometryError(f"-vmm: FEC {fec} VMM {number} appears twice")
        planes.setdefault((det, plane), []).append(f"{fec}.{number}")
    if not planes:
        raise GeometryError("The strip map has no VMMs")
    g = empty()
    for det in sorted({d for d, _ in planes}):
        add_detector(g, "strips", [N_CH * len(planes.get((det, p), [])) for p in (0, 1)], det)
    for (det, plane), names in sorted(planes.items()):
        n = N_CH * len(names)
        for index, name in enumerate(names):
            fec, number = parse_vmm(name)
            strips = [index * N_CH + (ch ^ 1 if swap else ch) for ch in range(N_CH)]
            if flips.get((det, plane)):
                strips = [n - 1 - s for s in strips]
            _replace(g, {"fec": fec, "vmm": number, "detector": [det] * N_CH, "plane": [plane] * N_CH,
                         "id0": strips, "id1": None})
    return validate(g)


def strip_map_file() -> Path:
    """Where vmm-web keeps its strip map."""
    return Path(os.environ.get("SNUSRS_DATA_DIR") or "~/snusrs_data").expanduser() / "strip_map.json"


def load_strip_map(path=None) -> tuple[dict, dict]:
    """(geometry, the strip map as vmm-web saved it)."""
    path = Path(path).expanduser() if path else strip_map_file()
    try:
        saved = json.loads(path.read_text())
    except OSError:
        raise GeometryError(f"There is no strip map of vmm-web in {path}: set it under Live monitor → Strip map…") from None
    except ValueError:
        raise GeometryError(f"{path} is not a strip map of vmm-web") from None
    if not isinstance(saved, dict):
        raise GeometryError(f"{path} is not a strip map of vmm-web")
    return from_strip_map(saved.get("vmm", ""), saved.get("axis", ""), bool(saved.get("swap"))), saved


# ── checks ───────────────────────────────────────────────────────────────────

def _ranges(numbers) -> str:
    """"3, 5–9" for a list of numbers, shortened if it is long."""
    numbers, parts = sorted(set(numbers)), []
    for n in numbers:
        if parts and parts[-1][1] == n - 1:
            parts[-1][1] = n
        else:
            parts.append([n, n])
    texts = [str(a) if a == b else f"{a}–{b}" for a, b in parts]
    return ", ".join(texts[:6]) + (" …" if len(texts) > 6 else "")


def checks(geometry: dict, vmms_with_data: list | None = None) -> list[dict]:
    """
    Mistakes and traps: [{"level": "error" | "warning" | "info", "text", "detector", "vmm"}].
    vmms_with_data is Capture.vmms() of a file that should fit.
    """
    found = []

    def add(level, text, detector=None, vmm=None):
        found.append({"level": level, "text": text, "detector": detector, "vmm": vmm})

    entries = geometry["vmms"]
    for e in entries:
        name = key(e)
        if not 1 <= e["fec"] <= 15 or not 0 <= e["vmm"] <= 15:
            add("error", f"VMM {name}: SRS data has FEC 1–15 and VMM 0–15", vmm=name)
        if not set(e["plane"]) <= {0, 1, 2}:
            add("error", f"VMM {name}: the plane must be 0, 1 or 2", vmm=name)
        if not any(v >= 0 for v in e["id0"]):
            add("warning", f"VMM {name} has no connected channel", vmm=name)
        if e["id1"] is not None:
            half = [ch for ch in range(N_CH) if (e["id0"][ch] < 0) != (e["id1"][ch] < 0)]
            if half:
                add("error", f"VMM {name}, channel {_ranges(half)}: only one of the two pad indices is set; "
                             "convertFile would count a pad 65535", vmm=name)
    if any(is_split(e) for e in entries):
        if any(e["id1"] is not None for e in entries):
            add("error", "A VMM is split between planes and another one reads pads: "
                         "convertFile cannot have both in one file")
        else:
            add("info", "A VMM is split between planes: needs a vmm-sdat version with flexible_geometry")

    for d in geometry["detectors"]:
        number = d["id"]
        if not 0 <= number <= 15:
            add("error", f"Detector {number}: convertFile has room for detectors 0–15 only", number)
        used: dict[tuple, list] = {}
        kinds = set()
        for e in entries:
            for ch in range(N_CH):
                if e["detector"][ch] == number:
                    kinds.add(e["id1"] is not None)
                    if e["id0"][ch] >= 0:
                        place_ = (e["id0"][ch], e["id1"][ch]) if e["id1"] is not None \
                            else (e["plane"][ch], e["id0"][ch])
                        used.setdefault(place_, []).append(f"{key(e)} ch {ch}")
        if len(kinds) > 1:
            add("error", f"Detector {number} mixes strips and pads", number)
            continue
        if not used:
            if not kinds:
                add("info", f"Detector {number} has no VMM yet", number)
            continue
        double = {p: who for p, who in used.items() if len(who) > 1}
        if double:
            place_, who = next(iter(double.items()))
            what = f"pad {place_[0]}, {place_[1]}" if True in kinds else f"plane {place_[0]}, strip {place_[1]}"
            add("error", f"Detector {number}: {len(double)} {'pad' if True in kinds else 'strip'}{'s' * (len(double) > 1)} "
                         f"read by more than one channel, e.g. {what} by {' and '.join(who[:2])}", number)
        if True not in kinds:
            planes = sorted({p for p, _ in used})
            for plane in planes:
                strips = [s for p, s in used if p == plane]
                connected = sum(len(who) for (p, _), who in used.items() if p == plane)
                if max(strips) >= connected:
                    add("warning", f"Detector {number}, plane {plane}: {connected} strips connected but numbers "
                                   f"go up to {max(strips)}; the histograms of convertFile stop at strip "
                                   f"{connected - 1} (the trees are complete)", number)
            if planes == [1]:
                add("info", f"Detector {number} has only plane 1: convertFile makes no histograms for it", number)

    if vmms_with_data is not None:
        hits = {f"{v['fec']}.{v['vmm']}": v for v in vmms_with_data}
        names = {key(e) for e in entries}
        missing = [name for name in hits if name not in names]
        if missing:
            n = sum(hits[name]["hits"] for name in missing)
            add("warning", f"{n} hits of VMM {', '.join(missing)} are not used: not mapped")
        for e in entries:
            v = hits.get(key(e))
            if v is None:
                add("warning", f"VMM {key(e)} is mapped but has no hits in the data", vmm=key(e))
                continue
            loose = [ch for ch in range(N_CH) if e["id0"][ch] < 0 and v["channels"][ch]]
            if loose:
                n = sum(v["channels"][ch] for ch in loose)
                add("warning", f"VMM {key(e)}: {n} hits on channels that are not connected "
                               f"({_ranges(loose)})", vmm=key(e))
    order = {"error": 0, "warning": 1, "info": 2}
    return sorted(found, key=lambda c: order[c["level"]])
