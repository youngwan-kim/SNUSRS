"""
Recorders write the SRS data of one subrun to a capture file.

dumpcap and tcpdump take the packets directly from the network interface, independent of this
program. The built-in writer stores what the live monitor receives; it needs no special rights.
"""
import asyncio
import os
import re
import shutil
import signal
import sys
import threading
import time
from pathlib import Path

from acquisition.monitor import get_monitor
from acquisition.pcapng import file_header, packet_block, udp_packet
from core.events import events
from core.settings import settings

START_TIMEOUT_S = 5
FLUSH_S = 1.0           # capture programs get packets from the kernel with some delay


class RecorderError(Exception):
    pass


class BuiltinRecorder:
    name = "built-in"

    def __init__(self, path: Path, daq_ip: str):
        self._path, self._daq_ip = path, daq_ip
        self._lock = threading.Lock()
        self._file = None
        self.size = self._packets = 0
        self.error: str | None = None

    async def start(self):
        self._file = open(self._path, "xb", buffering=1 << 20)
        self.size = self._file.write(file_header())
        get_monitor().sink = self._write

    def _write(self, data: bytes, sender: tuple[str, int]):     # called by the receiving thread
        with self._lock:
            if self._file is None or self.error:
                return
            try:
                packet = udp_packet(data, sender, (self._daq_ip, settings.data_port))
                self.size += self._file.write(packet_block(int(time.time() * 1e6), packet))
                self._packets += 1
            except OSError as exc:
                self.error = str(exc)

    async def stop(self) -> dict:
        get_monitor().sink = None
        with self._lock:
            file, self._file = self._file, None
        if file:
            try:
                file.close()        # writes what is still buffered
            except OSError as exc:
                self.error = self.error or str(exc)
        # packets lost before they reach this program show up as lost frames
        return {"bytes": self.size, "packets": self._packets, "dropped": 0}


class CaptureRecorder:
    """Runs dumpcap or tcpdump."""

    def __init__(self, program: str, path: Path, interface: str):
        self.name = Path(program).name
        self._path = path
        udp_filter = f"udp dst port {settings.data_port}"
        if self.name == "dumpcap":
            self._command = [program, "-q", "-i", interface, "-f", udp_filter, "-s", "0", "-B", "64",
                             "-w", str(path)]
        else:
            self._command = [program, "-n", "-i", interface, "-s", "0", "-B", "65536",
                             "-w", str(path), udp_filter]
        self._process: asyncio.subprocess.Process | None = None
        self._output = ""
        self._reader: asyncio.Task | None = None
        self._stopping = False

    @property
    def size(self) -> int:
        try:
            return self._path.stat().st_size
        except OSError:
            return 0

    @property
    def error(self) -> str | None:
        if self._process and self._process.returncode is not None and not self._stopping:
            return f"{self.name} stopped: {self._last_line()}"
        return None

    def _last_line(self) -> str:
        return (self._output.strip().splitlines() or ["no message"])[-1]

    async def _read_output(self):
        while chunk := await self._process.stderr.read(4096):
            self._output += chunk.decode(errors="replace")

    async def start(self):
        # own session: Ctrl+C in the terminal must not stop the capture before ACQ is off
        self._process = await asyncio.create_subprocess_exec(
            *self._command, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE, start_new_session=True)
        self._reader = asyncio.create_task(self._read_output())
        end = time.monotonic() + START_TIMEOUT_S
        while not re.search(r"listening on|Capturing on", self._output):
            if self._process.returncode is not None or time.monotonic() > end:
                await asyncio.sleep(0.1)
                message = self._last_line()
                await self.stop()
                raise RecorderError(f"{self.name}: {message}")
            await asyncio.sleep(0.05)

    async def stop(self) -> dict:
        self._stopping = True
        if self._process.returncode is None:
            await asyncio.sleep(FLUSH_S)
        if self._process.returncode is None:
            self._process.send_signal(signal.SIGINT)
            try:
                await asyncio.wait_for(self._process.wait(), 20)
            except TimeoutError:
                self._process.kill()
                events.error(f"{self.name} did not finish and was killed; the file may be incomplete")
        await self._reader
        return {"bytes": self.size, **self.parse_summary(self._output)}

    @staticmethod
    def parse_summary(output: str) -> dict:
        """Packet counts from the closing message; None if it is missing."""
        if m := re.search(r"received/dropped on interface .*?: (\d+)/(\d+)", output):   # dumpcap
            return {"packets": int(m[1]), "dropped": int(m[2])}
        captured = re.search(r"(\d+) packets? captured", output)                        # tcpdump
        dropped = re.search(r"(\d+) packets? dropped by kernel", output)
        return {"packets": int(captured[1]) if captured else None,
                "dropped": int(dropped[1]) if dropped else None}


async def _interface_to(ip: str) -> str | None:
    """Name of the network interface used to reach an address."""
    command = (["route", "-n", "get", ip] if sys.platform == "darwin"
               else ["ip", "-o", "route", "get", ip])
    try:
        process = await asyncio.create_subprocess_exec(
            *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    except OSError:
        return None
    output = (await process.communicate())[0].decode()
    m = re.search(r"(?:interface:|\bdev)\s+(\S+)", output)
    return m[1] if m else None


class RecorderFactory:
    """Opens the recorder for each subrun of a run and remembers which programs do not work."""

    def __init__(self, config: dict):
        self._fec_ips = [f["ip_fec"] for f in config["fecs"]]
        self._daq_ip = config["fecs"][0].get("ip_daq") or "0.0.0.0"
        self._programs: list[str] | None = None
        self._interface = ""

    async def _find_programs(self) -> list[str]:
        choice = settings.recorder
        if choice == "builtin":
            return []
        if choice not in ("auto", "dumpcap", "tcpdump"):
            raise RecorderError(f"Unknown recorder {choice!r}")
        names = ["dumpcap", "tcpdump"] if choice == "auto" else [choice]
        programs = [p for n in names if (p := shutil.which(n, path=_search_path()))]
        interfaces = ({settings.interface} if settings.interface
                      else {await _interface_to(ip) for ip in self._fec_ips})
        problem = None
        if not programs:
            problem = f"{' and '.join(names)} not found"
        elif len(interfaces) != 1 or None in interfaces:
            problem = "the FECs are not on one network interface; set SNUSRS_INTERFACE"
        else:
            self._interface = interfaces.pop()
            if choice == "auto" and self._interface.startswith("lo"):
                return []       # simulated FEC
        if problem is None:
            return programs
        if choice != "auto":
            raise RecorderError(problem)
        events.warning(f"Using the built-in recorder: {problem}")
        return []

    async def open(self, path: Path):
        """Start recording to a new file and return the recorder."""
        if self._programs is None:
            self._programs = await self._find_programs()
        while self._programs:
            recorder = CaptureRecorder(self._programs[0], path, self._interface)
            try:
                await recorder.start()
                return recorder
            except (RecorderError, OSError) as exc:
                if settings.recorder != "auto":
                    raise RecorderError(str(exc)) from None
                path.unlink(missing_ok=True)
                self._programs.pop(0)
                events.warning(f"Cannot record with {recorder.name}, trying the next recorder ({exc})")
        recorder = BuiltinRecorder(path, self._daq_ip)
        await recorder.start()
        return recorder


def _search_path() -> str:
    return os.pathsep.join([os.environ.get("PATH", ""), "/usr/sbin", "/usr/local/sbin", "/usr/bin"])
