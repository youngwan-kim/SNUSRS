"""Calibration endpoints."""
from fastapi import APIRouter, HTTPException

from api.deps import MANUAL
from calibration.calib_engine import PULSER_DAC, THRESHOLD_DAC, sweep_dac

router = APIRouter(prefix="/api/calib", tags=["calib"], dependencies=MANUAL)


@router.post("/pulser_dac")
async def pulser_dac():
    return await sweep_dac(PULSER_DAC)


@router.post("/threshold_dac")
async def threshold_dac():
    return await sweep_dac(THRESHOLD_DAC)


@router.post("/{name}")
async def not_available(name: str):
    raise HTTPException(501, f"The {name} calibration is being rewritten. Use vmmsc for now.")
