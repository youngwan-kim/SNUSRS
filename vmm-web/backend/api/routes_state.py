"""State and event log, pushed to every client."""
import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from core.events import events
from core.state import daq

router = APIRouter(prefix="/api", tags=["state"])


@router.get("/state")
async def get_state():
    return daq.public()


@router.get("/log")
def get_log(since: int = 0):
    return events.since(since)


@router.websocket("/ws")
async def state_ws(ws: WebSocket):
    """Sends {"state": …, "log": [new entries]} twice per second when something changed."""
    await ws.accept()
    last_id, last_state = 0, None
    try:
        while True:
            state, entries = daq.public(), events.since(last_id)
            if entries or state != last_state:
                await ws.send_json({"state": state, "log": entries})
                last_state = state
                last_id = entries[-1]["id"] if entries else last_id
            await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        pass
