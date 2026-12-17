import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

# Make backend packages importable when run from any directory
sys.path.insert(0, str(Path(__file__).parent))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s",
                    stream=sys.stdout)

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from acquisition.strips import strips
from api.routes_acq import router as acq_router
from api.routes_calib import router as calib_router
from api.routes_config import router as config_router
from api.routes_control import router as control_router
from api.routes_fec import router as fec_router
from api.routes_feed import router as feed_router
from api.routes_housekeeping import router as housekeeping_router
from api.routes_notify import router as notify_router
from api.routes_processing import router as processing_router
from api.routes_run import router as run_router
from api.routes_state import router as state_router
from calibration.controller import calibration
from config import folder as config_folder
from core.auth import AccessDenied
from core.command_log import command_log
from core.housekeeping import housekeeping
from core.keep_awake import keep_awake
from core.notify import notifier
from acquisition.archive import reference
from core.state import DaqError, daq
from run.controller import run
from run.processing import processor


@asynccontextmanager
async def lifespan(app: FastAPI):
    config_folder.restore()
    notifier.start()        # first, so that it sees the messages of recover()
    run.recover()
    strips.load()
    reference.load()
    housekeeping.start()
    processor.start()
    keep_awake.start(lambda: run.active or calibration.active or daq.acq_running)
    yield
    await housekeeping.stop()
    await calibration.shutdown()
    await run.shutdown()
    await keep_awake.stop()
    await processor.stop()
    command_log.close()
    await asyncio.to_thread(notifier.stop)     # sends what is still waiting


app = FastAPI(title="SNUSRS DAQ Control", lifespan=lifespan)
for router in (state_router, config_router, fec_router, acq_router, run_router, control_router,
               calib_router, housekeeping_router, processing_router, feed_router, notify_router):
    app.include_router(router)


@app.exception_handler(DaqError)
async def daq_error(request: Request, exc: DaqError):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(AccessDenied)
async def access_denied(request: Request, exc: AccessDenied):
    return JSONResponse({"detail": str(exc)}, status_code=403)


FRONTEND = Path(__file__).parent.parent / "frontend"
app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.get("/")
def root():
    return FileResponse(FRONTEND / "index.html")
