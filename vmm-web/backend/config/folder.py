"""
The folder of the configuration files. Chosen in the interface (Configuration → Folder…) and kept
for the next start in <data folder>/config_folder.json. SNUSRS_CONFIG_DIR, if set, wins at the start.
"""
import json
import os
from pathlib import Path

from core.events import events
from core.settings import _WEB_DIR, settings, vmmsc_config_dir

RECENT = 8
MAX_FOLDERS = 1000          # subfolders listed when browsing


def _saved_file() -> Path:
    return settings.data_dir / "config_folder.json"


def _read_saved() -> dict:
    try:
        saved = json.loads(_saved_file().read_text())
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def restore():
    """At the start: the folder chosen last time, unless SNUSRS_CONFIG_DIR is set."""
    if os.environ.get("SNUSRS_CONFIG_DIR"):
        return
    folder = _read_saved().get("folder")
    if folder and Path(folder).is_dir():
        settings.config_dir = Path(folder)


def _json_files(folder: Path) -> int:
    try:
        return sum(1 for p in folder.glob("*.json") if p.is_file())
    except OSError:
        return 0


def choose(path: str) -> dict:
    folder = Path(path).expanduser()
    if not folder.is_absolute():
        raise ValueError(f"Give the full path of the folder, not {path!r}")
    folder = folder.resolve()
    if not folder.is_dir():
        raise FileNotFoundError(f"No folder {folder}")
    settings.config_dir = folder
    saved = _read_saved()
    recent = [str(folder)] + [r for r in saved.get("recent", []) if r != str(folder)]
    try:
        _saved_file().parent.mkdir(parents=True, exist_ok=True)
        _saved_file().write_text(json.dumps({"folder": str(folder), "recent": recent[:RECENT]}, indent=2))
    except OSError as exc:
        events.warning(f"Configuration folder not kept for the next start: {exc}")
    events.info(f"Configuration folder: {folder}")
    return info()


def info() -> dict:
    """The folder now, and folders to offer: vmmsc, the simulator's, and the ones used recently."""
    offers = []
    def offer(label, folder):
        if folder and Path(folder).is_dir() and str(folder) not in (o["path"] for o in offers):
            offers.append({"label": label, "path": str(folder), "files": _json_files(Path(folder))})
    offer("vmmsc", vmmsc_config_dir())
    offer("Simulator", _WEB_DIR / "sim" / "configs")
    for folder in _read_saved().get("recent", []):
        offer("Used before", folder)
    return {"folder": str(settings.config_dir), "files": _json_files(settings.config_dir),
            "fixed": bool(os.environ.get("SNUSRS_CONFIG_DIR")), "offers": offers}


def browse(path: str = "") -> dict:
    """Subfolders of a folder on the DAQ PC, for choosing one."""
    folder = Path(path).expanduser() if path else settings.config_dir
    if not folder.is_dir():
        folder = Path.home()
    folder = folder.resolve()
    try:
        folders = sorted((p.name for p in folder.iterdir() if p.is_dir() and not p.name.startswith((".", "__"))),
                         key=str.lower)
    except OSError as exc:
        raise PermissionError(f"Cannot read {folder}: {exc.strerror}") from None
    return {"path": str(folder), "parent": str(folder.parent) if folder.parent != folder else None,
            "home": str(Path.home()), "folders": folders[:MAX_FOLDERS], "files": _json_files(folder)}
