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

A run of vmm-web gets one such folder per subrun, inside a folder of the run (see runs.py).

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
from vmmreco import runs
from vmmreco.capture import repair, zero_snaplen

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
    """The command in the folder of a conversion; for a run, that of its first subrun."""
    capture = runs.first_capture(capture)
    return [program, *prj.arguments(project, f"{_stem(capture)}.pcapng", "geometry.json", "calibration.json")]


@dataclass
class Job:
    capture: Path
    project: dict
    output: Path | None = None          # folder for the folders of the conversions
    run_folder: Path | None = None      # folder of the conversion of a whole run, for a subrun
    part: str | None = None             # name of the subrun, e.g. SubRun_000
    id: int = field(default_factory=count(1).__next__)
    state: str = "waiting"              # running, done, failed, cancelled
    folder: Path | None = None
    root: Path | None = None
    message: str = ""
    repaired: bool = False              # a corrected copy of the capture was converted, see capture.repair
    started: float | None = None
    seconds: float | None = None
    process: subprocess.Popen | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def public(self) -> dict:
        seconds = self.seconds if self.seconds is not None else time.time() - self.started if self.started else None
        name = f"{self.run_folder.name.rsplit('_', 1)[0]} / {self.part}" if self.run_folder else self.capture.name
        return {"id": self.id, "capture": str(self.capture), "name": name, "state": self.state,
                "run": self.run_folder and str(self.run_folder), "repaired": self.repaired,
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
        if self.run_folder:
            folder = self.run_folder / self.part
            try:
                folder.mkdir(parents=True)
            except OSError as exc:
                raise ConvertError(f"Cannot make {folder} ({exc.strerror}); choose another output folder") from None
        else:
            folder = new_folder((self.output or capture.parent / "reco").expanduser().resolve(), _stem(capture))
        self.folder = folder
        with open(capture, "rb") as f:
            broken = zero_snaplen(f.read(1 << 16))
        if broken:          # convertFile (libpcap of macOS) would read no packet; the copy goes after the conversion
            repair(capture, folder / f"{_stem(capture)}.pcapng")
            self.repaired = True
        else:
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
            capture = self.capture.expanduser().resolve()
            if self.repaired:           # the copy is as large as the capture; a link is enough from now on
                copy = self.folder / f"{_stem(capture)}.pcapng"
                copy.unlink(missing_ok=True)
                copy.symlink_to(capture)
            (self.folder / "conversion.json").write_text(json.dumps({
                "capture": str(capture), "command": words, "state": self.state,
                "message": self.message, "started": self.started, "seconds": self.seconds,
                "root": self.root and self.root.name, "corrected_copy": self.repaired}, indent=2))


def new_folder(parent: Path, stem: str) -> Path:
    """A new folder <stem>_<time> in parent, with _2, _3 … if that exists already."""
    base = f"{stem}_{time.strftime('%Y%m%d-%H%M%S')}"
    for n in count(1):
        folder = parent / (base if n == 1 else f"{base}_{n}")
        try:
            folder.mkdir(parents=True)
            return folder
        except FileExistsError:
            if not parent.is_dir():
                raise ConvertError(f"{parent} is not a folder") from None
        except OSError as exc:
            raise ConvertError(f"Cannot write to {parent} ({exc.strerror}); choose another output folder") from None


def jobs_for(paths: list, project: dict, output: Path | None = None) -> list[Job]:
    """One job per capture, and one per subrun of a run of vmm-web. The folder of a run's conversion is made here."""
    jobs = []
    for path in map(Path, paths):
        captures = runs.subruns(path) if path.expanduser().is_dir() else []
        if not captures:
            if path.expanduser().is_dir():
                raise ConvertError(f"{path} is neither a capture nor a run of vmm-web (run.json and SubRun_* folders)")
            jobs.append(Job(path, project, output))
            continue
        run = path.expanduser().resolve()
        folder = new_folder((output or run / "reco").expanduser().resolve(), run.name)
        jobs += [Job(c, project, output, folder, c.parent.name) for c in captures]
    return jobs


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
