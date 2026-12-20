"""
Project: geometry and reconstruction parameters in one file (*.vmmreco.json), and the arguments of
convertFile that follow from them.

    {"vmmreco": 1, "geometry": {...}, "parameters": {"bc": 44.444, ..., "detectors": {"1": {"dt": 200, ...}}}}

Values that are missing have their default. The names are those of the options of convertFile.
"""
import json
import math
import re
from pathlib import Path

from vmmreco import geometry as geo

SUFFIX = ".vmmreco.json"


class ProjectError(ValueError):
    """Shown to the user."""


def _p(name, label, default, help_, kind="number", low=None, high=None, whole=False, unit="", choices=None, only=None):
    return {"name": name, "label": label, "default": default, "help": help_, "kind": kind, "low": low, "high": high,
            "whole": whole, "unit": unit, "choices": choices, "only": only}


# One value for the whole conversion
COMMON = [
    _p("bc", "Bunch crossing clock", 44.444, "44.444 for the ESS firmware, 40 for the RD51 firmware.", low=1, high=1000,
       unit="MHz"),
    _p("tac", "TAC slope", 60, "As set in the configuration of the VMMs.", low=1, high=10000, unit="ns"),
    _p("df", "Data format", "SRS", "SRS: continuous readout. TRG: triggered firmware. MAX: MAXI-ROC.", "choice",
       choices=[["SRS", "SRS"], ["TRG", "Triggered (TRG)"], ["MAX", "MAXI-ROC (MAX)"]]),
    _p("coin", "Time used to match planes", "center-of-mass",
       "Which cluster time is compared between the planes.", "choice",
       choices=[["center-of-mass", "Centre of mass (charge)"], ["charge2", "Charge squared"], ["utpc", "µTPC (latest time)"]]),
    _p("algo", "Extra position (pos_algo)", 0, "What is written to pos_algo and time_algo of the clusters.", "choice",
       choices=[[0, "None"], [1, "Gaussian fit"], [2, "Centre of mass, only hits over threshold"],
                [3, "Charge squared, only hits over threshold"], [4, "Strip with the largest ADC"],
                [5, "Trigger pattern (NIP box on plane 2)"], [6, "µTPC with centre of mass"],
                [7, "µTPC with charge squared"], [10, "Pads: clusters around the largest ADC"]]),
    _p("hm", "High multiplicity", False,
       "Keep every combination of clusters in x and y that fits, not only the closest in time.", "switch"),
    _p("cal", "Calibration file", "", "ADC and time calibration from vmmsc (JSON). Empty: none.", "file"),
    _p("cahi", "Calibration histograms", False, "Histograms with and without the calibration.", "switch"),
    _p("t0", "Time corrections", "", "Subtracted from the times of a VMM, in ns: [[fec, vmm, ns], …], or run "
       "instead of ns for the first time of the run. Empty: none.", "text"),
    _p("n", "Hits to analyse", 0, "0: all.", low=0, high=2 ** 31 - 1, whole=True),
]

# One value for each detector
DETECTOR = [
    _p("th", "ADC threshold", 0, "Hits that carry the over-threshold flag always pass, whatever their ADC. "
       "−1: only those.", low=-1, high=1023, unit="ADC"),
    _p("cs", "Smallest cluster, one plane", 1, "Strips (or pads) in a cluster.", low=1, high=1000, whole=True),
    _p("ccs", "Smallest cluster, both planes", 2, "Strips of x and y together.", low=1, high=2000, whole=True,
       only="strips"),
    _p("dt", "Gap in time", 200, "Largest time between one hit of a cluster and the next.", low=0, high=1e6, unit="ns"),
    _p("spc", "Length in time", 500, "Largest time between the first and the last hit: drift gap divided by drift "
       "velocity.", low=0, high=1e6, unit="ns"),
    _p("mst", "Missing strips", 1, "Strips without hit allowed inside a cluster.", low=0, high=1000, whole=True,
       only="strips"),
    _p("mp0", "Missing pads in x", 0, "Pads without hit allowed inside a cluster.", low=0, high=1000, whole=True,
       only="pads"),
    _p("mp1", "Missing pads in y", 0, "Pads without hit allowed inside a cluster.", low=0, high=1000, whole=True,
       only="pads"),
    _p("dp", "Time between x and y", 200, "Largest time between the clusters of the two planes.", low=0, high=1e6,
       unit="ns", only="strips"),
    _p("crl", "Charge ratio x/y from", 0.5, "Clusters in x and y with another charge ratio are not matched.", low=0,
       high=1e6, only="strips"),
    _p("cru", "Charge ratio x/y up to", 2, "", low=0, high=1e6, only="strips"),
    _p("hits", "Save hits", True, "Tree hits.", "switch"),
    _p("planes", "Save clusters per plane", True, "Tree clusters_plane.", "switch", only="strips"),
    _p("clusters", "Save clusters of the detector", True, "Tree clusters_detector, and the histograms.", "switch"),
]


def _check(spec: dict, value, where=""):
    name = f"{spec['label']}{where}"
    if spec["kind"] == "switch":
        if type(value) is not bool:
            raise ProjectError(f"{name}: yes or no")
    elif spec["kind"] == "choice":
        if value not in [c[0] for c in spec["choices"]] or type(value) is bool:
            raise ProjectError(f"{name}: one of {', '.join(str(c[0]) for c in spec['choices'])}")
    elif spec["kind"] == "number":
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ProjectError(f"{name}: give a number")
        if not spec["low"] <= value <= spec["high"]:
            raise ProjectError(f"{name}: from {spec['low']:g} to {spec['high']:g}")
        if spec["whole"] and value != int(value):
            raise ProjectError(f"{name}: give a whole number")
        if spec["whole"]:
            return int(value)
    elif not isinstance(value, str):
        raise ProjectError(f"{name}: give a text")
    elif spec["name"] == "t0" and value.strip():
        text = re.sub(r"\s", "", value)
        one = r"\[\d+,\d+,(run|-?\d+(\.\d+)?)\]"
        if not re.fullmatch(rf"\[{one}(,{one})*\]", text):
            raise ProjectError(f"{name}: write [[fec, vmm, ns], …]")
        return text
    return value.strip() if isinstance(value, str) else value


def parameters(given: dict | None, geometry: dict) -> dict:
    """Complete and checked parameters, for the detectors of the geometry."""
    given = given or {}
    if not isinstance(given, dict) or not isinstance(given.get("detectors", {}), dict):
        raise ProjectError("These are not parameters")
    unknown = set(given) - {s["name"] for s in COMMON} - {"detectors"}
    for values in given.get("detectors", {}).values():
        if not isinstance(values, dict):
            raise ProjectError("These are not parameters")
        unknown |= set(values) - {s["name"] for s in DETECTOR}
    if unknown:
        raise ProjectError(f"Unknown parameter: {', '.join(sorted(map(str, unknown)))}")
    result = {s["name"]: _check(s, given.get(s["name"], s["default"])) for s in COMMON}
    result["detectors"] = {}
    for d in geometry["detectors"]:
        values = given.get("detectors", {}).get(str(d["id"]), {})
        where = f" (detector {d['id']})"
        result["detectors"][str(d["id"])] = new = {
            s["name"]: _check(s, values.get(s["name"], s["default"]), where) for s in DETECTOR}
        if new["crl"] > new["cru"]:
            raise ProjectError(f"The charge ratio{where} must go from the smaller to the larger value")
    return result


def arguments(project: dict, capture: str, geometry_file: str, calibration: str | None = None) -> list[str]:
    """Arguments of convertFile. The three files are given as convertFile should see them."""
    geometry = geo.validate(project["geometry"])
    p = parameters(project.get("parameters"), geometry)
    if not geometry["vmms"]:
        raise ProjectError("No VMM is mapped yet")
    for e in geometry["vmms"]:
        # convertFile writes these to fixed arrays without checking
        if not (0 <= e["vmm"] <= 15 and 0 <= e["fec"] <= 15 and all(0 <= d <= 15 for d in e["detector"])):
            raise ProjectError(f"VMM {geo.key(e)}: convertFile only takes FEC, VMM and detector numbers up to 15")

    # lists with one value for each detector, in the order in which convertFile meets them in the file
    order = list(dict.fromkeys(d for e in geometry["vmms"] for d in e["detector"]))
    kinds = {d["id"]: d["kind"] for d in geometry["detectors"]}

    def number(value) -> str:
        return str(int(value)) if value == int(value) else repr(value)

    def each(name) -> str:
        values = [number(p["detectors"][str(d)][name]) for d in order]
        return values[0] if len(values) == 1 else f"[{','.join(values)}]"

    def saved(name) -> str:
        return f"[{','.join(str(d) for d in order if p['detectors'][str(d)][name])}]"

    # -mst and -mp0 are the same parameter inside convertFile
    for d in order:
        if kinds[d] == "pads":
            p["detectors"][str(d)]["mst"] = p["detectors"][str(d)]["mp0"]
            p["detectors"][str(d)]["planes"] = False
    if not any(p["detectors"][str(d)][what] for d in order for what in ("hits", "planes", "clusters")):
        raise ProjectError("Nothing would be saved: choose hits or clusters")

    result = ["-f", capture, "-geo", geometry_file, "-bc", number(p["bc"]), "-tac", number(p["tac"])]
    for name in ("th", "cs", "ccs", "dt", "mst", "mp1", "spc", "dp", "crl", "cru"):
        result += [f"-{name}", each(name)]
    result += ["-coin", p["coin"], "-algo", str(p["algo"]),
               "-save", f"[{saved('hits')},{saved('planes')},{saved('clusters')}]",
               "-hm", str(int(p["hm"])),            # after -save, which switches it off again
               "-json", "0", "-n", str(p["n"]), "-df", p["df"], "-log", "INFO"]
    if p["cal"]:
        result += ["-cal", calibration or p["cal"], "-cahi", str(int(p["cahi"]))]
    if p["t0"]:
        result += ["-t0", p["t0"]]
    return result


# ── files ────────────────────────────────────────────────────────────────────

def load(path) -> tuple[dict, list[str]]:
    """A project, or a geometry file of vmm-sdat, which gets default parameters ("parameters": None)."""
    path = Path(path).expanduser()
    try:
        root = json.loads(path.read_text())
    except OSError as exc:
        raise ProjectError(f"Cannot read {path}: {exc.strerror}") from None
    except ValueError as exc:
        raise ProjectError(f"{path.name} is not valid JSON: {exc}") from None
    if not isinstance(root, dict) or "vmmreco" not in root:
        geometry, notes = geo.from_sdat(root, path.name)
        return {"geometry": geometry, "parameters": None}, notes
    if root["vmmreco"] != 1:
        raise ProjectError(f"{path.name} was written by a newer version of vmmreco")
    geometry = geo.validate(root.get("geometry"))
    return {"geometry": geometry, "parameters": parameters(root.get("parameters"), geometry)}, []


def text(project: dict) -> str:
    """Content of a project file, with one line for each VMM."""
    geometry = geo.validate(project["geometry"])
    values = json.dumps(parameters(project.get("parameters"), geometry), indent=2, ensure_ascii=False)
    lines = {name: ",\n".join(f"      {json.dumps(item)}" for item in geometry[name]) for name in ("detectors", "vmms")}
    return ('{\n  "vmmreco": 1,\n  "parameters": ' + values.replace("\n", "\n  ")
            + ',\n  "geometry": {\n' + ",\n".join(f'    "{name}": [\n{body}\n    ]' for name, body in lines.items())
            + "\n  }\n}\n")


def save(project: dict, path, overwrite=False) -> Path:
    path = Path(path).expanduser()
    if not path.name.endswith(SUFFIX):
        raise ProjectError(f"The name of a project must end in {SUFFIX}")
    content = text(project)
    try:
        with open(path, "w" if overwrite else "x") as f:
            f.write(content)
    except FileExistsError:
        raise ProjectError(f"{path.name} exists already") from None
    except OSError as exc:
        raise ProjectError(f"Cannot write {path}: {exc.strerror}") from None
    return path


def set_value(values: dict, geometry: dict, assignment: str):
    """--set of the command line: name=value for all detectors, or detector.name=value for one."""
    name, equals, value = assignment.partition("=")
    detector, dot, short = name.strip().rpartition(".")
    spec = {s["name"]: s for s in (DETECTOR if dot else COMMON + DETECTOR)}.get(short)
    if not equals or spec is None:
        raise ProjectError(f"{assignment}: write name=value or detector.name=value; names: "
                           + ", ".join(s["name"] for s in COMMON + DETECTOR))
    value = value.strip()
    if spec["kind"] == "switch":
        if value.lower() not in ("0", "1", "yes", "no", "true", "false"):
            raise ProjectError(f"{assignment}: yes or no")
        value = value.lower() in ("1", "yes", "true")
    elif spec["kind"] == "number" or spec["name"] == "algo":
        try:
            value = float(value) if spec["kind"] == "number" else int(value)
        except ValueError:
            raise ProjectError(f"{assignment}: give a number") from None
    if spec in COMMON:
        values[short] = value
        return
    known = [str(d["id"]) for d in geometry["detectors"]]
    if dot and detector not in known:
        raise ProjectError(f"{assignment}: there is no detector {detector}")
    for d in [detector] if dot else known:
        values.setdefault("detectors", {}).setdefault(d, {})[short] = value
