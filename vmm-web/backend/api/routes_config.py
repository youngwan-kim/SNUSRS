"""Configuration files and the active configuration."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.deps import CONTROL, MANUAL
from config.manager import list_configs, load_config, save_config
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
