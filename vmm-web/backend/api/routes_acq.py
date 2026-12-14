"""Acquisition control and live data."""
import asyncio
import time

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from acquisition import archive
from acquisition.archive import reference
from acquisition.channel_check import CheckParams, check
from acquisition.monitor import Histograms, get_monitor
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


class Source:
    """
    Which histograms a request is about: the live ones (default), a saved run or subrun
    (run=, subrun=), or the reference (reference=true).
    """

    def __init__(self, run: int | None = Query(None, ge=1, le=999999), subrun: int | None = Query(None, ge=0),
                 reference: bool = False):
        self.run, self.subrun, self.reference = run, subrun, reference

    def get(self) -> tuple[Histograms, dict | None]:
        if self.reference:
            return reference.histograms()
        if self.run is not None:
            return archive.run_histograms(self.run, self.subrun)
        if self.subrun is not None:
            raise DaqError("A subrun needs a run number")
        return get_monitor().hist, None


def _snapshot(hist: Histograms | None = None, source: dict | None = None) -> dict:
    snap = (get_monitor().snapshot() if source is None
            else {"running": False, **hist.snapshot(), "source": source})
    return snap | {"strips": strips.profiles(snap["channels_per_vmm"])}


@router.get("/status")
def acq_status(source: Source = Depends()):
    """Histograms, of the live data or of a saved run or the reference."""
    return _snapshot(*source.get())


class ReferenceRequest(BaseModel):
    run: int | None = None          # None: the live histograms
    subrun: int | None = None


@router.put("/reference", dependencies=CONTROL)
async def set_reference(req: ReferenceRequest):
    """Make a saved run or subrun, or the live histograms, the reference."""
    if req.run is None:
        hist, source = get_monitor().hist, {"kind": "live", "label": "Live histograms of "
                                            + time.strftime("%Y-%m-%d %H:%M")}
    else:
        hist, source = await asyncio.to_thread(archive.run_histograms, req.run, req.subrun)
    try:
        await asyncio.to_thread(reference.set, hist, source)
    except OSError as exc:
        raise DaqError(f"Cannot save the reference: {exc}") from None
    events.info(f"Reference histograms: {reference.info['label']}")
    return reference.public()


@router.delete("/reference", dependencies=CONTROL)
async def clear_reference():
    reference.clear()
    events.info("Reference histograms removed")
    return {"ok": True}


@router.get("/strip_map")
def get_strip_map():
    return {**strips.map.model_dump(), "planes": strips.map.planes()}


@router.put("/strip_map", dependencies=CONTROL)
async def put_strip_map(new: StripMap):
    strips.set(new)
    return {**new.model_dump(), "planes": new.planes()}


@router.get("/channel")
def channel(fec: int = Query(ge=0, le=15), vmm: int = Query(ge=0, le=15), channel: int = Query(ge=0, le=63),
            source: Source = Depends()):
    """Charge, TDC and BCID spectra of one channel. fec: the FEC ID in the data."""
    hist, _ = source.get()
    return hist.channel(fec, vmm, channel)


@router.get("/channel_check")
def channel_check(params: CheckParams = Depends(), source: Source = Depends()):
    """
    Noisy and dead channels per configured VMM, from the hits since the last reset, or of a saved
    run with the configuration of that run.
    """
    hist, _ = source.get()
    config = archive.run_config(source.run) if source.run is not None and not source.reference else daq.config
    if config is None:
        raise DaqError("Load a configuration first")
    hits, senders = hist.hits_per_channel()
    return check(config, hits, senders, params)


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
