"""Calibrations: start, stop, result and apply. The progress is part of the pushed state."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ValidationError

from api.deps import CONTROL, MANUAL
from calibration.controller import calibration
from calibration.routines import KINDS

router = APIRouter(prefix="/api/calib", tags=["calib"])


class StartRequest(BaseModel):
    kind: str
    params: dict = {}


@router.post("/start", dependencies=MANUAL)
async def start(req: StartRequest):
    if req.kind not in KINDS:
        raise HTTPException(404, f"Unknown calibration {req.kind}")
    try:
        params = KINDS[req.kind].params(**req.params)
    except ValidationError as exc:
        raise HTTPException(400, "; ".join(
            f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()))
    calibration.start(req.kind, params)
    return {"ok": True}


@router.post("/stop", dependencies=CONTROL)
async def stop():
    calibration.stop()
    return {"ok": True}


@router.get("/result")
async def result():
    if calibration.result is None:
        raise HTTPException(404, "There is no calibration result yet")
    return calibration.result


@router.post("/apply", dependencies=MANUAL)
async def apply():
    return calibration.apply()
