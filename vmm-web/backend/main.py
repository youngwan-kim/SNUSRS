import logging
import sys
from pathlib import Path

# Make backend packages importable when run from any directory
sys.path.insert(0, str(Path(__file__).parent))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s",
                    stream=sys.stdout)

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from api.routes_acq import router as acq_router
from api.routes_calib import router as calib_router
from api.routes_config import router as config_router
from api.routes_fec import router as fec_router
from api.routes_state import router as state_router
from core.state import DaqError

app = FastAPI(title="VMM Slow Control")
for router in (state_router, config_router, fec_router, acq_router, calib_router):
    app.include_router(router)


@app.exception_handler(DaqError)
async def daq_error(request: Request, exc: DaqError):
    return JSONResponse({"detail": str(exc)}, status_code=409)


FRONTEND = Path(__file__).parent.parent / "frontend"
app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.get("/")
def root():
    return FileResponse(FRONTEND / "index.html")
