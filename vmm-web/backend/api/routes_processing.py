"""Automatic convertFile after each subrun."""
from fastapi import APIRouter

from api.deps import CONTROL
from core.state import DaqError
from run import store
from run.controller import run
from run.processing import Processing, processor

router = APIRouter(prefix="/api/processing", tags=["processing"])


@router.put("", dependencies=CONTROL)
async def set_processing(new: Processing):
    processor.set(new)
    return new


@router.post("/run/{number}", dependencies=CONTROL)
async def convert_run(number: int):
    """Convert all files of a finished run (again), with the present arguments."""
    folder = store.run_dirs().get(number)
    if folder is None:
        raise DaqError(f"Run {number} not found")
    if run.active and run.folder == folder:
        raise DaqError("The run is still going on; its files are converted as they are closed")
    try:
        count = processor.submit_run(folder, number)
    except FileNotFoundError as exc:
        raise DaqError(str(exc)) from None
    if not count:
        raise DaqError(f"Run {number} has no data files")
    return {"files": count}
