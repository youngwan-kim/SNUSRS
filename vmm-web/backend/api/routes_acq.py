"""Acquisition control and live data."""
import asyncio

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from acquisition.monitor import get_monitor
from api.deps import CONTROL, MANUAL, no_run_but_locked
from core.events import events
from core.state import daq

router = APIRouter(prefix="/api/acq", tags=["acq"])


@router.post("/start", dependencies=MANUAL)
async def acq_start():
    return await daq.start_acq()


# also possible while an error message waits, because the message may ask for it
@router.post("/stop", dependencies=[*CONTROL, Depends(no_run_but_locked)])
async def acq_stop(force: bool = False):
    return await daq.stop_acq(force)


@router.post("/reset_histograms", dependencies=MANUAL)
async def reset_histograms():
    get_monitor().hist.reset()
    events.info("Histograms reset")
    return {"ok": True}


@router.get("/status")
def acq_status():
    return get_monitor().snapshot()


@router.get("/debug")
def acq_debug():
    """Packet counters, for diagnosing data reception."""
    return get_monitor().debug_snapshot()


@router.websocket("/ws")
async def acq_ws(ws: WebSocket):
    """Histogram snapshots, once per second."""
    await ws.accept()
    try:
        while True:
            await ws.send_json(get_monitor().snapshot())
            await asyncio.sleep(1.0)
    except WebSocketDisconnect:
        pass
