"""FEC commands. All act on the active configuration held by the server."""
from fastapi import APIRouter

from core.state import daq

router = APIRouter(prefix="/api/fec", tags=["fec"])


@router.post("/ping")
async def ping():
    return await daq.ping()


@router.post("/link_status")
async def link_status():
    return await daq.check_links()


@router.post("/configure")
async def configure():
    return await daq.configure()


@router.post("/reset")
async def reset():
    return await daq.reset()


@router.post("/i2c_status")
async def i2c_status():
    return await daq.read_monitor_adc()
