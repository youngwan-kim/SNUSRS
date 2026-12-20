"""
Runs convertFile of vmm-sdat. Every conversion has a folder of its own:

    reco/run7_20261218-201500/
        run7.pcapng                 link to the capture (convertFile writes next to its input)
        run7_20261218201502.root    result
        geometry.json               as given to convertFile
        project.vmmreco.json        geometry and parameters, to open again
        calibration.json            copy, if one is used
        conversion.json             capture, command, duration, how it ended
        convertFile.log

The parameters in the ROOT file itself are not reliable: vmm-sdat writes the charge ratio under most names.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path

from vmmreco import geometry as geo
from vmmreco import project as prj

LOG = "convertFile.log"


class ConvertError(ValueError):
    """Shown to the user."""


def find_program() -> str | None:
    """SNUSRS_CONVERT as for vmm-web, else convertFile on the PATH or in ~/vmm-sdat/build."""
    def usable(path: Path):
        return str(path) if path.is_file() and os.access(path, os.X_OK) else None
    wanted = os.environ.get("SNUSRS_CONVERT")
    if wanted:
        return usable(Path(wanted).expanduser())
    return shutil.which("convertFile") or usable(Path("~/vmm-sdat/build/convertFile").expanduser())


def need_program() -> str:
    program = find_program()
    if program is None:
        raise ConvertError(f"{os.environ.get('SNUSRS_CONVERT') or 'convertFile'} not found. Build vmm-sdat in "
                           "~/vmm-sdat/build, or give the program in SNUSRS_CONVERT")
    return program


def _stem(capture: Path) -> str:
    return re.sub(r"\.(pcapng|pcap)$", "", capture.name)


def command(program: str, capture: Path, project: dict) -> list[str]:
    return [program, *prj.arguments(project, f"{_stem(capture)}.pcapng", "geometry.json", "calibration.json")]


@dataclass
class Job:
    capture: Path
    project: dict
    output: Path | None = None          # folder for the folders of the conversions
    id: int = field(default_factory=count(1).__next__)
    state: str = "waiting"              # running, done, failed, cancelled
    folder: Path | None = None
    root: Path | None = None
    message: str = ""
    started: float | None = None
    seconds: float | None = None
    process: subprocess.Popen | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def public(self) -> dict:
        seconds = self.seconds if self.seconds is not None else time.time() - self.started if self.started else None
        return {"id": self.id, "capture": str(self.capture), "name": self.capture.name, "state": self.state,
                "folder": self.folder and str(self.folder), "root": self.root and str(self.root),
                "size": self.root.stat().st_size if self.root and self.root.exists() else None,
                "message": self.message, "started": self.started, "seconds": seconds}

    # ── running ──────────────────────────────────────────────────────────────

    def run(self):
        """Convert, and wait for the end. How it ended is in state and message."""
        with self._lock:
            if self.state != "waiting":
                return
            self.state, self.started = "running", time.time()
        try:
            self._run()
        except (OSError, ValueError) as exc:
            self._end("failed", str(exc))

    def cancel(self):
        with self._lock:
            if self.state == "waiting":
                self.state = "cancelled"
            elif self.state == "running":
                self.state = "cancelled"
                if self.process:
                    self.process.kill()

    def _end(self, state: str, message=""):
        with self._lock:
            if self.state == "running":
                self.state, self.message = state, message
            self.seconds = round(time.time() - self.started, 2)

    def _prepare(self) -> list[str]:
        program = need_program()
        capture = self.capture.expanduser().resolve()
        if not capture.is_file():
            raise ConvertError(f"There is no file {capture}")
        words = command(program, capture, self.project)         # checks the project first
        parent = (self.output or capture.parent / "reco").expanduser().resolve()
        base = f"{_stem(capture)}_{time.strftime('%Y%m%d-%H%M%S')}"
        for n in count(1):
            folder = parent / (base if n == 1 else f"{base}_{n}")
            try:
                folder.mkdir(parents=True)
                break
            except FileExistsError:
                if not parent.is_dir():
                    raise ConvertError(f"{parent} is not a folder") from None
            except OSError as exc:
                raise ConvertError(f"Cannot write to {parent} ({exc.strerror}); choose another output folder") from None
        self.folder = folder
        (folder / f"{_stem(capture)}.pcapng").symlink_to(capture)
        (folder / "geometry.json").write_text(geo.sdat_text(self.project["geometry"]))
        (folder / f"project{prj.SUFFIX}").write_text(prj.text(self.project))
        calibration = (self.project.get("parameters") or {}).get("cal")
        if calibration:
            try:
                shutil.copyfile(Path(calibration).expanduser(), folder / "calibration.json")
            except OSError as exc:
                raise ConvertError(f"Calibration file {calibration}: {exc.strerror}") from None
        return words

    def _run(self):
        words = self._prepare()
        # data taking on the same PC comes first
        nice = ["nice", "-n", "10"] if shutil.which("nice") else []
        log = self.folder / LOG
        try:
            with open(log, "wb") as out:
                out.write(f"$ {shlex.join(words)}\n\n".encode())
                out.flush()
                with self._lock:
                    if self.state == "running":
                        self.process = subprocess.Popen(nice + words, cwd=self.folder, stdin=subprocess.DEVNULL, stdout=out,
                                                        stderr=subprocess.STDOUT, start_new_session=True)
                code = self.process.wait() if self.process else None
            roots = sorted(self.folder.glob("*.root"))
            if code == 0 and re.search(rb"Total packets: 0\s", log.read_bytes()):
                self._end("failed", "convertFile could not read any packet of this capture")     # it ends with 0 all the same
            elif code == 0 and roots:
                self.root = roots[-1]
                self._end("done")
            elif code == 0:
                self._end("failed", "convertFile wrote no ROOT file")
            else:
                self._end("failed", _reason(log, code))
        finally:
            if self.seconds is None:
                self._end("failed", "The conversion was interrupted")
            (self.folder / "conversion.json").write_text(json.dumps({
                "capture": str(self.capture.expanduser().resolve()), "command": words, "state": self.state,
                "message": self.message, "started": self.started, "seconds": self.seconds,
                "root": self.root and self.root.name}, indent=2))


def _reason(log: Path, code: int | None) -> str:
    """Why convertFile failed. After a wrong option it prints all its help, with the reason near the end."""
    lines = [line.strip() for line in log.read_text(errors="replace").splitlines()[1:] if line.strip()]
    telling = [line for line in lines if re.search(r"ERROR:|FATAL|what\(\)|terminating|Assertion|symbol not found|"
                                                   r"error while loading|Library not loaded", line)]
    if not telling:         # ROOT that does not work: the first message is the cause, what follows is a consequence
        telling = [line for line in lines if "error:" in line][:1]
    how = f"stopped by signal {-code}" if code is not None and code < 0 else f"exit code {code}"
    last = (telling or lines or ["no output"])[-1]
    return f"convertFile {how}: {last[:300]}"


class Queue:
    """Conversions of the interface, one after the other."""

    def __init__(self):
        self.jobs: list[Job] = []
        self._wake = threading.Condition()
        self._thread: threading.Thread | None = None
        self._stopped = False

    def add(self, jobs: list[Job]):
        with self._wake:
            self.jobs += jobs
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, daemon=True)
                self._thread.start()
            self._wake.notify()

    def get(self, number: int) -> Job:
        for job in self.jobs:
            if job.id == number:
                return job
        raise ConvertError(f"There is no conversion {number}")

    def busy(self) -> bool:
        return any(job.state in ("waiting", "running") for job in self.jobs)

    def _work(self):
        while True:
            with self._wake:
                while not (waiting := [j for j in self.jobs if j.state == "waiting"]):
                    if self._stopped:
                        return
                    self._wake.wait()
            waiting[0].run()

    def stop(self):
        """Cancel everything, when the server stops."""
        with self._wake:
            self._stopped = True
            for job in self.jobs:
                job.cancel()
            self._wake.notify()
        if self._thread:
            self._thread.join(5)
