"""
Runs vmm-sdat convertFile on each subrun file once it is closed, one file at a time, in the
background. The run does not wait for it.

The program is set on the DAQ PC (SNUSRS_CONVERT); the arguments are set in the interface. Its output
goes next to the data file:

    SubRun_000/Run_0033_SubRun_000_20261212-201500.pcapng
               Run_0033_SubRun_000_20261212-201500.convert.log
"""
import asyncio
import json
import os
import shlex
import shutil
import time
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator

from core.events import events
from core.settings import settings

PLACEHOLDERS = {"file": "/data/Run_0001_SubRun_000.pcapng", "name": "Run_0001_SubRun_000",
                "folder": "/data", "run": 1, "subrun": 0}


class Processing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    arguments: str = "-f {file} -bc 44.4444 -df SRS"

    @field_validator("arguments")
    @classmethod
    def _check(cls, value: str) -> str:
        expand(value, **PLACEHOLDERS)
        if "{file}" not in value:
            raise ValueError("The arguments must contain {file}")
        return value


def expand(arguments: str, **values) -> list[str]:
    """Split like a shell would, without running one, and fill in the placeholders."""
    try:
        words = shlex.split(arguments)
    except ValueError as exc:
        raise ValueError(f"Cannot split the arguments: {exc}") from None
    try:
        return [word.format(**values) for word in words]
    except KeyError as exc:
        raise ValueError(f"Unknown placeholder {{{exc.args[0]}}}; use {{file}}, {{name}}, {{folder}}, "
                         "{run} or {subrun}") from None
    except (ValueError, IndexError) as exc:
        raise ValueError(f"Wrong placeholder: {exc}. Write {{{{ and }}}} for braces.") from None


def find_program() -> str | None:
    """SNUSRS_CONVERT, else convertFile on the PATH or in ~/vmm-sdat/build."""
    if settings.convert_program:
        path = Path(settings.convert_program).expanduser()
        return str(path) if path.is_file() and os.access(path, os.X_OK) else None
    found = shutil.which("convertFile")
    default = Path("~/vmm-sdat/build/convertFile").expanduser()
    return found or (str(default) if default.is_file() and os.access(default, os.X_OK) else None)


class Processor:
    def __init__(self):
        self.settings = Processing()
        self._queue: asyncio.Queue | None = None
        self._task: asyncio.Task | None = None
        self._process: asyncio.subprocess.Process | None = None
        self.current: str | None = None
        self.last: dict | None = None
        self._waiting: list[str] = []

    @property
    def _file(self) -> Path:
        return settings.data_dir / "processing.json"

    def public(self) -> dict:
        return {**self.settings.model_dump(), "program": find_program(),
                "wanted": settings.convert_program or "convertFile",
                "current": self.current, "waiting": len(self._waiting), "last": self.last}

    def load(self):
        try:
            self.settings = Processing(**json.loads(self._file.read_text()))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            events.warning(f"Processing settings not read, using the defaults: {exc}")

    def set(self, new: Processing):
        self.settings = new
        self._file.parent.mkdir(parents=True, exist_ok=True)
        self._file.write_text(json.dumps(new.model_dump(), indent=2))
        events.info(f"Processing {'on' if new.enabled else 'off'}: convertFile {new.arguments}")

    def start(self):
        self.load()
        self._queue = asyncio.Queue()
        self._task = asyncio.create_task(self._work())

    async def stop(self):
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        if self._waiting:
            events.warning(f"Server stopping: {len(self._waiting)} file(s) were not converted")

    # ── jobs ─────────────────────────────────────────────────────────────────

    def after_subrun(self, path: Path, run: int, subrun: int):
        """Called when a subrun file is closed."""
        if self.settings.enabled:
            if find_program() is None:
                events.warning(f"{self.public()['wanted']} not found: {path.name} is not converted")
                return
            self.submit(path, run, subrun)

    def submit(self, path: Path, run: int, subrun: int):
        self._waiting.append(path.name)
        self._queue.put_nowait((path, run, subrun, self.settings.arguments))

    async def _work(self):
        while True:
            path, run, subrun, arguments = await self._queue.get()
            self._waiting.remove(path.name)
            self.current = path.name
            try:
                self.last = await self._convert(path, run, subrun, arguments)
            except asyncio.CancelledError:
                if self._process and self._process.returncode is None:
                    self._process.kill()
                    events.warning(f"convertFile of {path.name} was cut off; its output is incomplete")
                raise
            finally:
                self.current = self._process = None

    async def _convert(self, path: Path, run: int, subrun: int, arguments: str) -> dict:
        program = find_program()
        result = {"file": path.name, "ok": False, "seconds": 0.0, "message": None, "time": time.time()}
        if program is None:
            result["message"] = "convertFile not found"
            events.warning(f"Not converted, convertFile not found: {path.name}")
            return result
        args = expand(arguments, file=str(path), name=path.stem, folder=str(path.parent),
                      run=run, subrun=subrun)
        command = [program, *args]
        if shutil.which("nice"):
            command = ["nice", "-n", "10", *command]      # data taking comes first
        log_path = path.with_suffix(".convert.log")
        start = time.monotonic()
        events.info(f"Converting {path.name}")
        try:
            with open(log_path, "wb") as log:
                log.write(f"$ {shlex.join(command)}\n\n".encode())
                log.flush()
                self._process = await asyncio.create_subprocess_exec(
                    *command, cwd=path.parent, stdin=asyncio.subprocess.DEVNULL, stdout=log,
                    stderr=asyncio.subprocess.STDOUT, start_new_session=True)
                code = await self._process.wait()
        except OSError as exc:
            code, result["message"] = None, str(exc)
        result["seconds"] = round(time.monotonic() - start, 1)
        if code == 0:
            result["ok"] = True
            events.info(f"Converted {path.name} in {result['seconds']:g} s")
        else:
            result["message"] = result["message"] or f"exit code {code}: {_last_line(log_path)}"
            events.warning(f"convertFile failed on {path.name}: {result['message']} "
                           f"(see {log_path.name})")
        return result

    def submit_run(self, folder: Path, run: int) -> int:
        """Convert every subrun file of a finished run again. Returns the number of files."""
        if find_program() is None:
            raise FileNotFoundError(f"{self.public()['wanted']} not found on the DAQ PC")
        files = sorted(folder.glob("SubRun_*/*.pcapng"))
        for path in files:
            self.submit(path, run, int(path.parent.name.split("_")[1]))
        return len(files)


def _last_line(path: Path) -> str:
    try:
        lines = path.read_text(errors="replace").strip().splitlines()
    except OSError:
        return "no output"
    return lines[-1][:200] if len(lines) > 2 else "no output"


processor = Processor()
