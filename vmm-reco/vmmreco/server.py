"""
Server of the interface. It listens on this computer only, works for one user and keeps no state
but the last captures read: the geometry lives in the page and comes with every request.
"""
import os
import shlex
import shutil
import socket
import subprocess
import threading
import time
import webbrowser
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from vmmreco import geometry as geo
from vmmreco import preview
from vmmreco import project as prj
from vmmreco import results as res
from vmmreco import runs
from vmmreco.capture import MAX_HITS, Capture, CaptureError, read_capture
from vmmreco.convert import LOG, ConvertError, Queue, command, find_program, jobs_for, need_program

ROOT = Path(__file__).resolve().parents[1]
FRONTEND, SHARED = ROOT / "frontend", ROOT.parent / "vmm-web" / "frontend"
LOCAL = {"127.0.0.1", "localhost", "::1"}
CAPTURES = runs.CAPTURES



@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.queue = Queue()
    yield
    app.state.queue.stop()


app = FastAPI(title="VMM Reco", lifespan=lifespan)
app.state.start_capture = None
BROWSERS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]


@app.middleware("http")
async def local_only(request: Request, call_next):
    """Other web pages open in the same browser must not reach the files of the user."""
    origin = request.headers.get("origin")
    if request.url.hostname not in LOCAL or (origin and urlsplit(origin).netloc != request.headers.get("host")):
        return JSONResponse({"detail": "Only for pages of this server"}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(geo.GeometryError)
@app.exception_handler(CaptureError)
@app.exception_handler(prj.ProjectError)
@app.exception_handler(ConvertError)
@app.exception_handler(res.ResultError)
async def refused(request: Request, exc: ValueError):
    return JSONResponse({"detail": str(exc)}, status_code=400)


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OpenCapture(Body):
    path: str
    hits: int | None = Field(MAX_HITS, ge=1)


class LoadGeometry(Body):
    path: str


class SaveGeometry(Body):
    path: str
    geometry: dict
    overwrite: bool = False


class SaveProject(SaveGeometry):
    parameters: dict


class Convert(Body):
    captures: list[str] = Field(min_length=1)
    geometry: dict
    parameters: dict
    output: str = ""                # folder; empty: "reco" next to each capture


class Results(Body):
    paths: list[str] = Field(min_length=1, max_length=2)        # two: to compare
    detector: int | None = None                                 # None: the first
    position: str = ""                                          # see results.POSITIONS
    fe55: bool = False                                          # look for the escape peak too
    fit_low: float | None = None                                # ADC; both empty: around the highest peak
    fit_high: float | None = None
    cells: int = Field(8, ge=1, le=64)                          # of the gain map, in x and in y


class Cluster(Body):
    path: str
    detector: int
    number: int = 0
    near: tuple[float, float] | None = None
    position: str = ""


class Edit(Body):
    geometry: dict
    operations: list[dict] = []
    vmms: list[dict] | None = None          # as /api/open gives them, for the comparison with the data


class Check(Body):
    path: str
    hits: int | None = Field(MAX_HITS, ge=1)
    geometry: dict
    detector: int
    window: float = preview.WINDOW_NS
    bc: float = Field(44.4444, gt=0)
    tac: float = Field(60.0, ge=0)


_captures: OrderedDict[tuple, Capture] = OrderedDict()
_reading = threading.Lock()


def get_capture(path: str, hits: int | None) -> Capture:
    """Read a file, or take it from memory if it has not changed. For a run of vmm-web: its first subrun."""
    file = runs.first_capture(path)
    try:
        stat = file.stat()
    except OSError as exc:
        raise CaptureError(f"Cannot read {file}: {exc.strerror}") from None
    wanted = (str(file), stat.st_mtime_ns, stat.st_size, hits)
    with _reading:
        if wanted not in _captures:
            _captures[wanted] = read_capture(file, hits)
            while len(_captures) > 2:
                _captures.popitem(last=False)
        _captures.move_to_end(wanted)
        return _captures[wanted]


@app.get("/api/start")
def start():
    return {"capture": app.state.start_capture}


@app.get("/api/files")
def files(folder: str = "", kind: str = "capture"):
    """Folders, and the captures, ROOT or JSON files in one folder. Runs of vmm-web (for captures) and the
    conversions of whole runs (for ROOT files) are listed apart from the folders: they can be chosen."""
    here = Path(folder).expanduser() if folder else Path.cwd()
    here = here.resolve()
    if here.is_file():
        here = here.parent
    endings = CAPTURES if kind == "capture" else (".root",) if kind == "root" else (".json",)
    folders, found, whole = [], [], []
    try:
        for item in os.scandir(here):
            if item.name.startswith("."):
                continue
            try:
                if item.is_dir() and kind == "capture" and runs.is_run(item.path):
                    whole.append(runs.describe(item.path))
                elif item.is_dir() and kind == "root" and (parts := runs.result_parts(item.path)):
                    whole.append({"name": item.name, "subruns": len(parts)})
                elif item.is_dir():
                    folders.append(item.name)
                elif item.name.endswith(endings):
                    stat = item.stat()
                    found.append({"name": item.name, "size": stat.st_size, "time": stat.st_mtime})
            except OSError:
                continue                    # e.g. a link to nothing
    except OSError as exc:
        raise CaptureError(f"Cannot open {here}: {exc.strerror}") from None
    return {"folder": str(here), "parent": str(here.parent) if here.parent != here else None,
            "folders": sorted(folders, key=str.lower), "files": sorted(found, key=lambda f: f["name"].lower()),
            "runs": sorted(whole, key=lambda r: r["name"].lower())}


@app.post("/api/open")
def open_capture(body: OpenCapture):
    capture = get_capture(body.path, body.hits)
    run = runs.describe(body.path) if runs.is_run(body.path) else None
    notes = ([f"Run {run['name']}: {run['subruns']} subruns; the first one is shown"] if run else []) + capture.notes
    return {"path": str(Path(body.path).expanduser()) if run else str(capture.path),
            "name": f"{run['name']} ({run['subruns']} subruns)" if run else capture.path.name, "run": run,
            "hits": capture.n_hits, "frames": capture.frames, "lost_frames": capture.lost_frames,
            "sample": capture.truncated, "notes": notes, "vmms": capture.vmms(), "zero_snaplen": capture.zero_snaplen}


@app.post("/api/geometry/load")
def load_geometry(body: LoadGeometry):
    """A geometry file of vmm-sdat, or a project, which has parameters too."""
    project, notes = prj.load(body.path)
    return {**project, "notes": notes}


@app.get("/api/strip-map")
def strip_map():
    """The strip map of vmm-web's Live monitor as a geometry."""
    geometry, saved = geo.load_strip_map()
    return {"geometry": geometry, "saved": saved, "path": str(geo.strip_map_file())}


@app.post("/api/geometry/save")
def save_geometry(body: SaveGeometry):
    return {"path": str(geo.save(body.geometry, body.path, body.overwrite))}


@app.post("/api/project/save")
def save_project(body: SaveProject):
    return {"path": str(prj.save({"geometry": body.geometry, "parameters": body.parameters}, body.path, body.overwrite))}


@app.post("/api/geometry/edit")
def edit_geometry(body: Edit):
    geometry = geo.edit(body.geometry, body.operations)
    return {"geometry": geometry, "checks": geo.checks(geometry, body.vmms)}


@app.post("/api/check")
def check(body: Check):
    geo.validate(body.geometry)
    return preview.check_mapping(get_capture(body.path, body.hits), body.geometry, body.detector, body.window,
                                 body.bc, body.tac)


@app.get("/api/parameters")
def parameters():
    """What the form shows."""
    return {"common": prj.COMMON, "detector": prj.DETECTOR, "program": find_program()}


def _project(body: Convert) -> dict:
    return {"geometry": geo.validate(body.geometry), "parameters": body.parameters}


@app.post("/api/convert/command")
def convert_command(body: Convert):
    """The command line as it would be run in the folder of the conversion."""
    return {"command": shlex.join(command(find_program() or "convertFile", Path(body.captures[0]), _project(body)))}


@app.post("/api/convert")
def convert(body: Convert):
    need_program()
    project = _project(body)
    for c in body.captures:
        command("convertFile", Path(c), project)            # refuse now what cannot work
    jobs = jobs_for(body.captures, project, Path(body.output) if body.output else None)
    app.state.queue.add(jobs)
    return [job.public() for job in jobs]


@app.get("/api/jobs")
def jobs():
    return [job.public() for job in reversed(app.state.queue.jobs)]


@app.post("/api/jobs/{number}/cancel")
def cancel(number: int):
    job = app.state.queue.get(number)
    job.cancel()
    return job.public()


@app.get("/api/jobs/{number}/log")
def job_log(number: int):
    """The last part of the output of convertFile."""
    job = app.state.queue.get(number)
    try:
        with open((job.folder or Path()) / LOG, "rb") as f:
            f.seek(max(0, f.seek(0, os.SEEK_END) - 100_000))
            return {"log": f.read().decode(errors="replace")}
    except OSError:
        return {"log": job.message}


@app.post("/api/results")
def results(body: Results):
    opened = [res.open_result(p) for p in body.paths]
    detectors = sorted({d for r in opened for d in r.detectors()})
    if not detectors:
        raise res.ResultError("The file is empty: there are neither hits nor clusters in it")
    detector = body.detector if body.detector in detectors else detectors[0]
    fit_range = (body.fit_low, body.fit_high) if body.fit_low is not None and body.fit_high is not None else None
    if fit_range and fit_range[0] >= fit_range[1]:
        raise res.ResultError("The fit range needs a lower and a higher end")
    return {**res.plots(opened, detector, body.position, body.fe55, fit_range, body.cells), "detector": detector, "positions": res.POSITIONS,
            "paths": [str(r.path) for r in opened], "partial": any(r.partial for r in opened),
            "parts": [[str(p.path.parent) for p in r.parts] for r in opened]}


@app.post("/api/results/cluster")
def cluster(body: Cluster):
    return res.cluster(res.open_result(body.path), body.detector, body.number, body.near, body.position)


app.mount("/static", StaticFiles(directory=FRONTEND), name="static")
app.mount("/shared", StaticFiles(directory=SHARED), name="shared")


@app.get("/")
def page():
    return FileResponse(FRONTEND / "index.html")


def _listen(port: int, any_port: bool) -> socket.socket:
    """Take the port; if it is in use, another one if that is allowed."""
    s = socket.socket()
    if os.name == "posix":
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("127.0.0.1", port))
    except OSError:
        if not any_port:
            s.close()
            raise ConvertError(f"Port {port} is in use, perhaps by another vmmreco: open http://127.0.0.1:{port}/, "
                               "or choose another port with --port") from None
        s.bind(("127.0.0.1", 0))
    return s


def serve(capture: str | None, port: int, browser: bool, window: bool = False):
    """Run the server until Ctrl+C, or with a window of its own until that is closed."""
    import uvicorn
    if capture:
        app.state.start_capture = str(Path(capture).expanduser().resolve())
    listening = _listen(port, any_port=window)
    url = f"http://127.0.0.1:{listening.getsockname()[1]}/"
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    if window and (webview := _webview()):
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listening]}, daemon=True)
        thread.start()
        while not server.started and thread.is_alive():
            time.sleep(0.05)
        webview.create_window("VMM Reco", url, width=1400, height=900, text_select=True)
        # not private: the page remembers the last folder
        webview.start(private_mode=False, storage_path=str(Path("~/.local/state/snusrs/vmmreco").expanduser()))
        try:
            if app.state.queue.busy():
                print("The window is closed; waiting for the conversions to end (Ctrl+C cancels them)")
            while app.state.queue.busy():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        server.should_exit = True
        thread.join(10)
        return
    if browser or window:
        threading.Timer(1.0, _browser_window if window else webbrowser.open, [url]).start()
    print(f"vmmreco: {url}  (Ctrl+C stops it)")
    server.run(sockets=[listening])


def _webview():
    try:
        import webview
        return webview
    except ImportError:
        return None


def _browser_window(url: str):
    """Chrome or Edge without browser controls, else the default browser."""
    browser = next((b for b in map(shutil.which, BROWSERS) if b), None)
    if browser:
        subprocess.Popen([browser, f"--app={url}", "--window-size=1400,900"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    else:
        webbrowser.open(url)
