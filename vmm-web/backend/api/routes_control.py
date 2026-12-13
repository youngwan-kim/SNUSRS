"""Taking and releasing control of the DAQ."""
import os
import signal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel

from api.deps import CONTROL, MANUAL, local_client, only_local
from core.auth import access, password_is_set
from core.events import events

router = APIRouter(prefix="/api/control", tags=["control"])


class TakeRequest(BaseModel):
    name: str = ""
    password: str = ""


@router.get("")
def control_info(request: Request):
    return {"local": local_client(request), "password_set": password_is_set()}


@router.post("/take")
async def take(req: TakeRequest, request: Request):
    return await access.take(req.name, local_client(request), req.password)


@router.post("/alive", dependencies=CONTROL)
async def alive():
    return {"ok": True}


@router.post("/release")
async def release(x_control_token: str | None = Header(None)):
    access.release(x_control_token)
    return {"ok": True}


@router.post("/shutdown", dependencies=[*MANUAL, Depends(only_local)])
async def shutdown():
    """Stop this server. uvicorn finishes the current requests first."""
    events.info("Server is shutting down")
    os.kill(os.getpid(), signal.SIGTERM)
    return {"ok": True}
