"""Notifications: settings (controller only, secrets masked) and a test message."""
import asyncio

from fastapi import APIRouter

from api.deps import CONTROL
from core.notify import NotifySettings, notifier
from core.state import DaqError

router = APIRouter(prefix="/api/notify", tags=["notify"])


@router.get("", dependencies=CONTROL)
async def get_settings():
    return notifier.masked()


@router.put("", dependencies=CONTROL)
async def put_settings(new: NotifySettings):
    notifier.set(new)
    return notifier.masked()


@router.post("/test", dependencies=CONTROL)
async def test():
    """Send a test message now to every channel; channel → None or the error."""
    if not notifier.settings.channels():
        raise DaqError("No notification channel is set up")
    return await asyncio.to_thread(notifier.send, "Test message. Notifications work.",
                                   f"{notifier.settings.name}: test message")
