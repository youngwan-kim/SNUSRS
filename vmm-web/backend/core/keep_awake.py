"""
Keeps the DAQ PC from going to sleep while data is being taken.

macOS: caffeinate. Linux: systemd-inhibit. Windows: SetThreadExecutionState. The helper programs
watch the server process, so they also end when the server is killed.
"""
import asyncio
import os
import shutil
import sys
from collections.abc import Callable

from core.events import events
from core.settings import settings

CHECK_S = 1.0


def _command() -> list[str] | None:
    pid = str(os.getpid())
    if sys.platform == "darwin" and (program := shutil.which("caffeinate")):
        return [program, "-i", "-m", "-s", "-w", pid]       # idle sleep, disk sleep, sleep on AC power
    if sys.platform.startswith("linux") and (program := shutil.which("systemd-inhibit")):
        tail = shutil.which("tail") or "tail"
        return [program, "--what=sleep:idle", "--who=SNUSRS DAQ", "--why=Taking data", "--mode=block",
                tail, f"--pid={pid}", "-f", "/dev/null"]
    return None


class KeepAwake:
    def __init__(self):
        self.held = False
        self.method: str | None = None
        self.problem: str | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._task: asyncio.Task | None = None

    def public(self) -> dict:
        return {"enabled": settings.keep_awake, "held": self.held, "method": self.method,
                "problem": self.problem}

    def start(self, needed: Callable[[], bool]):
        """needed() says whether the PC must stay awake now; asked every second."""
        if settings.keep_awake:
            self._task = asyncio.create_task(self._loop(needed))

    async def stop(self):
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        await self._release()

    async def _loop(self, needed: Callable[[], bool]):
        while True:
            if needed() and not self.held:
                await self._hold()
            elif not needed() and self.held:
                await self._release()
            elif self.held and self._process and self._process.returncode is not None:
                self._failed(f"{self.method} stopped")
            await asyncio.sleep(CHECK_S)

    async def _hold(self):
        self.held = True
        if sys.platform == "win32":
            import ctypes
            # ES_CONTINUOUS | ES_SYSTEM_REQUIRED, for the thread of the event loop
            if ctypes.windll.kernel32.SetThreadExecutionState(0x80000001):
                self.method = "SetThreadExecutionState"
                events.info("Keeping the PC awake while taking data")
            else:
                self._failed("SetThreadExecutionState failed")
            return
        command = _command()
        if command is None:
            self._failed("no caffeinate or systemd-inhibit found")
            return
        self.method = os.path.basename(command[0])
        try:
            self._process = await asyncio.create_subprocess_exec(
                *command, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE)
        except OSError as exc:
            self._failed(str(exc))
            return
        await asyncio.sleep(0.2)
        if self._process.returncode is not None:
            message = (await self._process.stderr.read()).decode(errors="replace").strip()
            self._failed(message.splitlines()[-1] if message else f"{self.method} stopped")
            return
        events.info(f"Keeping the PC awake while taking data ({self.method})")

    def _failed(self, problem: str):
        """Reported once per hold; the PC may go to sleep, which the operator must know."""
        if self.problem != problem:
            events.warning(f"Cannot keep the PC awake: {problem}. Switch off sleep in the system settings.")
        self.problem = problem
        self._process = None

    async def _release(self):
        if not self.held:
            return
        self.held = False
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        process, self._process = self._process, None
        if process and process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), 5)
            except TimeoutError:
                process.kill()
        if self.method and not self.problem:
            events.info("The PC may sleep again")
        self.method = None


keep_awake = KeepAwake()
