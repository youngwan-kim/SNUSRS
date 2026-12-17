"""Configuration files and the active configuration."""
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from acquisition.archive import run_config, run_folder
from api.deps import CONTROL, MANUAL
from config import folder, history
from config.manager import list_configs, load_config, save_config
from core.state import DaqError
from run import store
from core.events import events
from core.state import daq

router = APIRouter(prefix="/api/config", tags=["config"])


class LoadRequest(BaseModel):
    filename: str


class ActiveConfig(BaseModel):
    config: dict
    name: str | None = None
    base_revision: int | None = None


class SaveRequest(BaseModel):
    filename: str
    backup: bool = True


def _active() -> dict:
    return {"config": daq.config, "name": daq.config_name, "revision": daq.revision}


@router.get("/list")
def get_config_list():
    return list_configs()


class FolderRequest(BaseModel):
    folder: str


@router.get("/folder")
def get_folder():
    return folder.info()


@router.put("/folder", dependencies=CONTROL)
def put_folder(req: FolderRequest):
    try:
        return folder.choose(req.folder)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.get("/browse", dependencies=CONTROL)
def get_browse(path: str = ""):
    """Folders on the DAQ PC; only for the window with control, which may also choose one."""
    try:
        return folder.browse(path)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


@router.get("/active")
def get_active():
    return _active()


@router.put("/active", dependencies=MANUAL)
async def put_active(req: ActiveConfig):
    daq.set_config(req.config, req.name, req.base_revision)
    return {"name": daq.config_name, "revision": daq.revision}


@router.post("/load", dependencies=MANUAL)
async def post_load(req: LoadRequest):
    try:
        config = load_config(req.filename)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:               # bad name or invalid JSON
        raise HTTPException(400, str(exc))
    daq.set_config(config, req.filename)
    events.info(f"Configuration {req.filename} loaded")
    return _active()


@router.post("/save", dependencies=CONTROL)
async def post_save(req: SaveRequest):
    """Save the active configuration to a file."""
    if daq.config is None:
        raise HTTPException(409, "No configuration loaded")
    try:
        save_config(req.filename, daq.config, req.backup)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except OSError as exc:
        raise HTTPException(500, f"Cannot save {req.filename}: {exc}")
    daq.config_name = req.filename
    events.info(f"Configuration saved as {req.filename}")
    return {"saved": req.filename}


# ── history and comparison ─────────────────────────────────────────────────────

def _source(spec: str) -> tuple[dict, str]:
    """
    A configuration and its name, from "active", "file:<name>", "history:<entry>" or "run:<number>".
    """
    kind, _, name = spec.partition(":")
    try:
        if kind == "active":
            if daq.config is None:
                raise DaqError("No configuration is active")
            return daq.config, daq.config_name or "active"
        if kind == "file":
            return load_config(name), name
        if kind == "history":
            entry = next((e for e in history.entries() if e["id"] == name), None)
            label = f"{entry['name']} (sent {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(entry['time']))})" \
                if entry else name
            return history.read(name), label
        if kind == "run":
            number = int(name)
            _, info = run_folder(number)
            return run_config(number), f"run {number} ({info.get('config_name') or 'unnamed'})"
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    except (ValueError, OSError) as exc:
        raise HTTPException(400, f"Cannot read {spec}: {exc}")
    raise HTTPException(400, f"Unknown configuration source {spec!r}")


@router.get("/history")
def get_history():
    """What can be compared: the history of sent configurations, files and runs."""
    runs = [{"run": r["run"], "run_type": r.get("run_type"), "start": r.get("start"),
             "config_name": r.get("config_name")} for r in store.list_runs(200)]
    return {"history": history.entries()[:500], "files": list_configs(), "runs": runs}


@router.get("/diff")
def get_diff(a: str, b: str):
    """Register differences from configuration a to configuration b."""
    config_a, name_a = _source(a)
    config_b, name_b = _source(b)
    return {"a": name_a, "b": name_b, "changes": history.diff(config_a, config_b)}


class RestoreRequest(BaseModel):
    source: str


@router.post("/restore", dependencies=MANUAL)
async def post_restore(req: RestoreRequest):
    """Make a configuration from the history or of a run the active one."""
    if not req.source.startswith(("history:", "run:")):
        raise HTTPException(400, "Only history entries and runs can be restored")
    config, name = _source(req.source)
    if req.source.startswith("history:"):
        name = name.split(" (sent ")[0]
    else:
        name = (store.read_info(run_folder(int(req.source[4:]))[0]) or {}).get("config_name") or name
    daq.set_config(config, name)
    events.info(f"Configuration {name} restored from {req.source.replace(':', ' ')}")
    return _active()
