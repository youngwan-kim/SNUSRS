"""Conditions that requests have to meet before they reach the DAQ."""
from fastapi import Depends, Header, Request

from core.auth import AccessDenied, access, is_local
from run.controller import run


def local_client(request: Request) -> bool:
    return is_local(request.client.host if request.client else None)


async def has_control(x_control_token: str | None = Header(None)):
    access.check(x_control_token)


async def only_local(request: Request):
    if not local_client(request):
        raise AccessDenied("Only possible on the DAQ PC")


async def no_run():
    run.require_idle()


async def no_run_but_locked():
    run.require_idle(allow_locked=True)


CONTROL = [Depends(has_control)]                            # may be used during a run
MANUAL = [Depends(has_control), Depends(no_run)]            # would disturb a run
