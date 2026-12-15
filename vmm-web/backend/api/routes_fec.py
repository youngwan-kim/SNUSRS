"""FEC commands. All act on the active configuration held by the server."""
from fastapi import APIRouter

from api.deps import CONTROL, MANUAL
from core.state import daq

router = APIRouter(prefix="/api/fec", tags=["fec"])


@router.post("/ping", dependencies=CONTROL)
async def ping():
    return await daq.ping()


@router.post("/link_status", dependencies=CONTROL)
async def link_status():
    return await daq.check_links()


@router.post("/configure", dependencies=MANUAL)
async def configure():
    return await daq.configure()


@router.post("/reset", dependencies=MANUAL)
async def reset():
    return await daq.reset()


@router.post("/i2c_status", dependencies=CONTROL)
async def i2c_status():
    return await daq.read_monitor_adc()
