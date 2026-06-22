"""Acquisition control: start / stop across all FECs in a config."""
import asyncio
import struct as _struct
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


# ── pcap-ng helpers ───────────────────────────────────────────────────────────
# All blocks use little-endian byte order (the file's own byte-order magic
# tells readers which endianness to use; we always write LE).

def _pcapng_shb() -> bytes:
    """Section Header Block — 28 bytes."""
    length = 28
    return (
        _struct.pack("<II", 0x0A0D0D0A, length)
        + _struct.pack("<IHH", 0x1A2B3C4D, 1, 0)   # magic, version 1.0
        + _struct.pack("<Q",  0xFFFFFFFFFFFFFFFF)    # section length = unknown
        + _struct.pack("<I",  length)
    )


def _pcapng_idb(link_type: int = 147, snaplen: int = 65535) -> bytes:
    """Interface Description Block — 20 bytes.
    link_type 147 = LINKTYPE_USER0 (private/custom, raw SRS UDP payload).
    """
    length = 20
    return (
        _struct.pack("<II", 0x00000001, length)
        + _struct.pack("<HHI", link_type, 0, snaplen)
        + _struct.pack("<I", length)
    )


def _pcapng_epb(ts_us: int, data: bytes) -> bytes:
    """Enhanced Packet Block for one SRS data packet."""
    pad = (4 - len(data) % 4) % 4
    padded = data + b"\x00" * pad
    ts_hi = (ts_us >> 32) & 0xFFFFFFFF
    ts_lo =  ts_us        & 0xFFFFFFFF
    cap_len = orig_len = len(data)
    body = _struct.pack("<IIIII", 0, ts_hi, ts_lo, cap_len, orig_len) + padded
    length = 4 + 4 + len(body) + 4
    return _struct.pack("<II", 0x00000006, length) + body + _struct.pack("<I", length)


# ── pcapng live-stream WebSocket ──────────────────────────────────────────────

@router.websocket("/pcap/ws")
async def pcap_ws(ws: WebSocket):
    """Stream a valid pcapng file (SHB + IDB + EPBs) to the browser in real time."""
    await ws.accept()
    monitor = get_monitor()

    loop  = asyncio.get_event_loop()
    queue: asyncio.Queue = asyncio.Queue(maxsize=4096)
    monitor.register_pcap_client(queue, loop)

    try:
        await ws.send_bytes(_pcapng_shb() + _pcapng_idb())
        while True:
            try:
                ts_us, data = await asyncio.wait_for(queue.get(), timeout=5.0)
                await ws.send_bytes(_pcapng_epb(ts_us, data))
            except asyncio.TimeoutError:
                pass   # keep-alive; client disconnect detected on next send
    except WebSocketDisconnect:
        pass
    finally:
        monitor.unregister_pcap_client(queue)


# ── histogram live-stream WebSocket ──────────────────────────────────────────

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
