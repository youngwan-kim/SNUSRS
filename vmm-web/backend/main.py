import sys
import logging
from pathlib import Path

# Make backend packages importable when run from any directory
sys.path.insert(0, str(Path(__file__).parent))

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s %(name)s: %(message)s",
    stream=sys.stdout,
)

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from api.routes_config import router as config_router
from api.routes_fec    import router as fec_router
from api.routes_acq    import router as acq_router
from api.routes_calib  import router as calib_router
from api.routes_fs     import router as fs_router

app = FastAPI(title="VMM Slow Control Web")

app.include_router(config_router)
app.include_router(fec_router)
app.include_router(acq_router)
app.include_router(calib_router)
app.include_router(fs_router)

FRONTEND = Path(__file__).parent.parent / "frontend"
app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.get("/")
def root():
    return FileResponse(FRONTEND / "index.html")
