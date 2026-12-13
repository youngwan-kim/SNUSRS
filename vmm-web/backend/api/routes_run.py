"""Runs."""
from fastapi import APIRouter
from pydantic import BaseModel

from api.deps import CONTROL
from core.housekeeping import housekeeping
from run import store
from run.controller import run

router = APIRouter(prefix="/api/run", tags=["run"])


class RunRequest(BaseModel):
    run_type: str
    subrun_length_s: int
    n_subruns: int = 1
    comment: str = ""
    run: int | None = None          # None: next free number


@router.post("/start", dependencies=CONTROL)
async def start(req: RunRequest):
    housekeeping.require_acknowledged()
    return run.start(**req.model_dump())


@router.post("/stop", dependencies=CONTROL)
async def stop():
    run.stop()
    return {"ok": True}


@router.post("/acknowledge", dependencies=CONTROL)
async def acknowledge():
    run.acknowledge()
    return {"ok": True}


@router.get("/list")
def list_runs():
    return store.list_runs()
