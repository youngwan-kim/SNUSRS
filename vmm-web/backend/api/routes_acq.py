"""Acquisition control and live data."""
import asyncio

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect

from acquisition.channel_check import CheckParams, check
from acquisition.monitor import get_monitor
from acquisition.strips import StripMap, strips
from api.deps import CONTROL, MANUAL, no_run_but_locked
from core.events import events
from core.state import DaqError, daq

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


def _snapshot() -> dict:
    snap = get_monitor().snapshot()
    return snap | {"strips": strips.profiles(snap["channels_per_vmm"])}


@router.get("/status")
def acq_status():
    return _snapshot()


@router.get("/strip_map")
def get_strip_map():
    return {**strips.map.model_dump(), "planes": strips.map.planes()}


@router.put("/strip_map", dependencies=CONTROL)
async def put_strip_map(new: StripMap):
    strips.set(new)
    return {**new.model_dump(), "planes": new.planes()}


@router.get("/channel")
def channel(fec: int = Query(ge=0, le=15), vmm: int = Query(ge=0, le=15), channel: int = Query(ge=0, le=63)):
    """Charge, TDC and BCID spectra of one channel. fec: the FEC ID in the data."""
    return get_monitor().channel(fec, vmm, channel)


@router.get("/channel_check")
def channel_check(params: CheckParams = Depends()):
    """Noisy and dead channels per configured VMM, from the hits since the last reset."""
    if daq.config is None:
        raise DaqError("Load a configuration first")
    hits, senders = get_monitor().hist.hits_per_channel()
    return check(daq.config, hits, senders, params)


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
            await ws.send_json(_snapshot())
            await asyncio.sleep(1.0)
    except WebSocketDisconnect:
        pass
