"""Acquisition control and live data."""
import asyncio

import anyio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from acquisition.monitor import PCAP_QUEUE_SIZE, get_monitor
from acquisition.pcapng import file_header
from core.events import events
from core.state import daq

router = APIRouter(prefix="/api/acq", tags=["acq"])


@router.post("/start")
async def acq_start():
    return await daq.start_acq()


@router.post("/stop")
async def acq_stop(force: bool = False):
    return await daq.stop_acq(force)


@router.post("/reset_histograms")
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


@router.websocket("/pcap/ws")
async def pcap_ws(ws: WebSocket):
    """Stream a pcapng file of the incoming data to the browser."""
    await ws.accept()
    monitor = get_monitor()
    queue: asyncio.Queue = asyncio.Queue(maxsize=PCAP_QUEUE_SIZE)
    dropped_before = monitor.pcap_dropped

    async def send():
        try:
            await ws.send_bytes(file_header())
            while True:
                await ws.send_bytes(await queue.get())
        except WebSocketDisconnect:
            pass

    monitor.register_pcap_client(queue, asyncio.get_running_loop())
    try:
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(send)
            while (await ws.receive())["type"] != "websocket.disconnect":
                pass
            tasks.cancel_scope.cancel()
    finally:
        monitor.unregister_pcap_client(queue)
        if dropped := monitor.pcap_dropped - dropped_before:
            events.error(f"Recording is incomplete: {dropped} packets were dropped")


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
