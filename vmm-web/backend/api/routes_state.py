"""State and event log, pushed to every client."""
import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from calibration.controller import calibration
from core.auth import access
from core.events import events
from core.housekeeping import housekeeping
from core.state import daq
from run.controller import run

router = APIRouter(prefix="/api", tags=["state"])


def public_state() -> dict:
    return {**daq.public(), "run": run.public(), "calib": calibration.public(),
            "housekeeping": housekeeping.public(),
            "control": access.public()}


@router.get("/state")
async def get_state():
    return public_state()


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
            state, entries = public_state(), events.since(last_id)
            if entries or state != last_state:
                await ws.send_json({"state": state, "log": entries})
                last_state = state
                last_id = entries[-1]["id"] if entries else last_id
            await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        pass
