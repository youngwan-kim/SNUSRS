"""
Server of the interface. It listens on this computer only, works for one user and keeps no state
but the last captures read: the geometry lives in the page and comes with every request.
"""
import os
import threading
import webbrowser
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from vmmreco import geometry as geo
from vmmreco import preview
from vmmreco.capture import MAX_HITS, Capture, CaptureError, read_capture

ROOT = Path(__file__).resolve().parents[1]
FRONTEND, SHARED = ROOT / "frontend", ROOT.parent / "vmm-web" / "frontend"
LOCAL = {"127.0.0.1", "localhost", "::1"}
CAPTURES = (".pcapng", ".pcap")

app = FastAPI(title="VMM Reco")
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
    endings = CAPTURES if kind == "capture" else (".json",)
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
    geometry, notes = geo.load(body.path)
    return {"geometry": geometry, "notes": notes}


@app.post("/api/geometry/save")
def save_geometry(body: SaveGeometry):
    return {"path": str(geo.save(body.geometry, body.path, body.overwrite))}


@app.post("/api/geometry/edit")
def edit_geometry(body: Edit):
    geometry = geo.edit(body.geometry, body.operations)
    return {"geometry": geometry, "checks": geo.checks(geometry, body.vmms)}


@app.post("/api/check")
def check(body: Check):
    geo.validate(body.geometry)
    return preview.check_mapping(get_capture(body.path, body.hits), body.geometry, body.detector, body.window,
                                 body.bc, body.tac)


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
