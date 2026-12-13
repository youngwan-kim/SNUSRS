"""Housekeeping: hardware readings, alarm limits and alarms."""
from fastapi import APIRouter

from api.deps import CONTROL
from core.housekeeping import Limits, housekeeping

router = APIRouter(prefix="/api/housekeeping", tags=["housekeeping"])


@router.get("/history")
def history():
    """Temperatures per VMM ("fec.hybrid.vmm"): [[time, °C], …]."""
    return housekeeping.history_points()


@router.put("/limits", dependencies=CONTROL)
async def set_limits(limits: Limits):
    housekeeping.set_limits(limits)
    return limits


@router.post("/read", dependencies=CONTROL)
async def read_now():
    housekeeping.read_now()
    return {"ok": True}


@router.post("/acknowledge", dependencies=CONTROL)
async def acknowledge():
    housekeeping.acknowledge()
    return {"ok": True}
