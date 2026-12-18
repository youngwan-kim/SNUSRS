"""
Server of the interface. It listens on this computer only, works for one user and keeps no state
but the last captures read: the geometry lives in the page and comes with every request.
"""
import os
import shlex
import threading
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
from vmmreco.capture import MAX_HITS, Capture, CaptureError, read_capture
from vmmreco.convert import LOG, ConvertError, Job, Queue, command, find_program, need_program

ROOT = Path(__file__).resolve().parents[1]
FRONTEND, SHARED = ROOT / "frontend", ROOT.parent / "vmm-web" / "frontend"
LOCAL = {"127.0.0.1", "localhost", "::1"}
CAPTURES = (".pcapng", ".pcap")



@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.queue = Queue()
    yield
    app.state.queue.stop()


app = FastAPI(title="VMM Reco", lifespan=lifespan)
app.state.start_capture = None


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
    """Read a file, or take it from memory if it has not changed."""
    file = Path(path).expanduser()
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
    """Folders, and the captures or JSON files in one folder."""
    here = Path(folder).expanduser() if folder else Path.cwd()
    here = here.resolve()
    if here.is_file():
        here = here.parent
    endings = CAPTURES if kind == "capture" else (".root",) if kind == "root" else (".json",)
    folders, found = [], []
    try:
        for item in os.scandir(here):
            if item.name.startswith("."):
                continue
            try:
                if item.is_dir():
                    folders.append(item.name)
                elif item.name.endswith(endings):
                    stat = item.stat()
                    found.append({"name": item.name, "size": stat.st_size, "time": stat.st_mtime})
            except OSError:
                continue                    # e.g. a link to nothing
    except OSError as exc:
        raise CaptureError(f"Cannot open {here}: {exc.strerror}") from None
    return {"folder": str(here), "parent": str(here.parent) if here.parent != here else None,
            "folders": sorted(folders, key=str.lower), "files": sorted(found, key=lambda f: f["name"].lower())}


@app.post("/api/open")
def open_capture(body: OpenCapture):
    capture = get_capture(body.path, body.hits)
    return {"path": str(capture.path), "name": capture.path.name, "hits": capture.n_hits, "frames": capture.frames,
            "lost_frames": capture.lost_frames, "sample": capture.truncated, "notes": capture.notes,
            "vmms": capture.vmms()}


@app.post("/api/geometry/load")
def load_geometry(body: LoadGeometry):
    """A geometry file of vmm-sdat, or a project, which has parameters too."""
    project, notes = prj.load(body.path)
    return {**project, "notes": notes}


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
    jobs = [Job(Path(c), project, Path(body.output) if body.output else None) for c in body.captures]
    for job in jobs:
        command("convertFile", job.capture, project)        # refuse now what cannot work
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
    return {**res.plots(opened, detector, body.position), "detector": detector, "positions": res.POSITIONS,
            "paths": [str(r.path) for r in opened], "partial": any(r.partial for r in opened)}


@app.post("/api/results/cluster")
def cluster(body: Cluster):
    return res.cluster(res.open_result(body.path), body.detector, body.number, body.near, body.position)


app.mount("/static", StaticFiles(directory=FRONTEND), name="static")
app.mount("/shared", StaticFiles(directory=SHARED), name="shared")


@app.get("/")
def page():
    return FileResponse(FRONTEND / "index.html")


def serve(capture: str | None, port: int, browser: bool):
    import uvicorn
    if capture:
        app.state.start_capture = str(Path(capture).expanduser().resolve())
    url = f"http://127.0.0.1:{port}/"
    if browser:
        threading.Timer(1.0, webbrowser.open, [url]).start()
    print(f"vmmreco: {url}  (Ctrl+C stops it)")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
