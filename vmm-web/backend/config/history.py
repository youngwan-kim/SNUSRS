"""
Every configuration that was sent to the FECs, kept in <data folder>/config_history/, plus the
comparison of two configurations register by register.
"""
import json
import re
import time
from pathlib import Path

from core.settings import settings

KEEP = 1000             # newest files kept
_NAME = re.compile(r"(\d{8}-\d{6})(?:-(\d+))?_(.*)\.json")


def folder() -> Path:
    return settings.data_dir / "config_history"


def _files() -> list[Path]:
    """Oldest first; files of the same second are numbered."""
    if not folder().is_dir():
        return []
    found = [(m[1], int(m[2] or 0), p) for p in folder().glob("*.json") if (m := _NAME.fullmatch(p.name))]
    return [p for *_, p in sorted(found)]


def record(config: dict, name: str | None) -> str | None:
    """Keep a copy unless it is the same as the newest one. Returns the file name of a new copy."""
    files = _files()
    if files:
        try:
            if json.loads(files[-1].read_text()) == config:
                return None
        except (OSError, ValueError):
            pass
    folder().mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9._-]", "_", re.sub(r"\.json$", "", name or "unnamed"))[:60] or "unnamed"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path, n = folder() / f"{stamp}_{stem}.json", 1
    while path.exists():
        path, n = folder() / f"{stamp}-{n}_{stem}.json", n + 1
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(config, indent=4))
    tmp.replace(path)
    for old in files[:max(len(files) + 1 - KEEP, 0)]:
        old.unlink(missing_ok=True)
    return path.name


def entries() -> list[dict]:
    """Newest first: {"id": file name, "name", "time"}."""
    result = []
    for path in reversed(_files()):
        m = _NAME.fullmatch(path.name)
        result.append({"id": path.name, "name": m[3] + ".json",
                       "time": time.mktime(time.strptime(m[1], "%Y%m%d-%H%M%S"))})
    return result


def read(entry: str) -> dict:
    if not _NAME.fullmatch(entry):
        raise ValueError(f"Invalid history entry: {entry!r}")
    return json.loads((folder() / entry).read_text())


# ── comparison ─────────────────────────────────────────────────────────────────

_CHANNEL = re.compile(r"channel(\d+)")


def _flatten(config: dict) -> tuple[dict, set]:
    """{(place, register, channel or None): value} and the places: FECs, hybrids and VMMs."""
    values, places = {}, set()

    def walk(place: str, data: dict, skip: tuple = ()):
        places.add(place)
        for key, value in data.items():
            if key in skip:
                continue
            if isinstance(value, dict) and (m := _CHANNEL.fullmatch(key)):
                for reg, v in value.items():
                    values[(place, reg, int(m[1]))] = v
            elif isinstance(value, dict | list):
                values[(place, key, None)] = json.dumps(value, sort_keys=True)
            else:
                values[(place, key, None)] = value

    for fec in config.get("fecs", []):
        fp = f"FEC {fec.get('fec')}"
        walk(fp, fec, ("hybrids", "fec"))
        for hybrid in fec.get("hybrids", []):
            hp = f"{fp} hybrid {hybrid.get('hybrid')}"
            walk(hp, hybrid, ("vmm0", "vmm1", "hybrid"))
            for chip in (0, 1):
                if isinstance(hybrid.get(f"vmm{chip}"), dict):
                    walk(f"{hp} VMM {chip}", hybrid[f"vmm{chip}"])
    return values, places


def _ranges(numbers: list[int]) -> str:
    parts, start = [], None
    for i, n in enumerate(numbers):
        if start is None:
            start = n
        if i + 1 == len(numbers) or numbers[i + 1] != n + 1:
            parts.append(str(start) if start == n else f"{start}–{n}")
            start = None
    return ", ".join(parts)


def diff(a: dict, b: dict) -> list[dict]:
    """
    Differences as rows {"where", "register", "channels", "a", "b"}. Channels with the same change
    are put together; a FEC, hybrid or VMM that only one side has is one row.
    """
    va, pa = _flatten(a)
    vb, pb = _flatten(b)
    rows = []
    only = sorted((pa ^ pb), key=len)
    gone = []
    for place in only:
        if any(place.startswith(g + " ") for g in gone):
            continue
        gone.append(place)
        rows.append({"where": place, "register": "", "channels": None,
                     "a": "present" if place in pa else "absent", "b": "present" if place in pb else "absent"})
    groups: dict[tuple, list[int]] = {}
    for key in sorted(va.keys() | vb.keys(), key=lambda k: (k[0], k[1], -1 if k[2] is None else k[2])):
        place, reg, ch = key
        if place in only or any(place.startswith(g + " ") for g in gone):
            continue
        x, y = va.get(key), vb.get(key)
        if x == y:
            continue
        if ch is None:
            rows.append({"where": place, "register": reg, "channels": None, "a": x, "b": y})
        else:
            groups.setdefault((place, reg, json.dumps(x), json.dumps(y)), []).append(ch)
    for (place, reg, x, y), channels in groups.items():
        rows.append({"where": place, "register": reg, "channels": _ranges(channels),
                     "a": json.loads(x), "b": json.loads(y)})
    order = {p: i for i, p in enumerate(sorted(pa | pb))}
    rows.sort(key=lambda r: (order.get(r["where"], -1), r["register"], r["channels"] is not None))
    return rows
