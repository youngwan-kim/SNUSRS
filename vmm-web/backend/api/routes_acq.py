"""Acquisition control: start / stop across all FECs in a config."""
import asyncio
import logging
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from fec.socket import get_fec_socket
from fec.config_module import FECController
from acquisition.monitor import AcqMonitor, get_monitor

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/acq", tags=["acq"])


class AcqRequest(BaseModel):
    config: dict
    broadcast: bool = False


@router.post("/start")
async def acq_start(req: AcqRequest):
    sock = get_fec_socket()
    results = {}
    for fec_cfg in req.config.get("fecs", []):
        ctrl = FECController(fec_cfg, sock)
        ok = await ctrl.acq_on(broadcast=req.broadcast)
        results[fec_cfg.get("ip_fec", "?")] = ok
    # start the monitor
    monitor = get_monitor()
    monitor.start(req.config)
    return {"ok": all(results.values()), "details": results}


@router.post("/stop")
async def acq_stop(req: AcqRequest):
    sock = get_fec_socket()
    results = {}
    for fec_cfg in req.config.get("fecs", []):
        ctrl = FECController(fec_cfg, sock)
        ok = await ctrl.acq_off(broadcast=req.broadcast)
        results[fec_cfg.get("ip_fec", "?")] = ok
    monitor = get_monitor()
    monitor.stop()
    return {"ok": all(results.values()), "details": results}


@router.get("/status")
def acq_status():
    monitor = get_monitor()
    return monitor.snapshot()


@router.get("/debug")
def acq_debug():
    """Raw packet and hit counters for diagnosing DAQ reception."""
    monitor = get_monitor()
    return monitor.debug_snapshot()


@router.websocket("/ws")
async def acq_ws(ws: WebSocket):
    """Push live histogram snapshots to the browser every second."""
    await ws.accept()
    monitor = get_monitor()
    try:
        while True:
            snapshot = monitor.snapshot()
            await ws.send_json(snapshot)
            await asyncio.sleep(1.0)
    except WebSocketDisconnect:
        pass
