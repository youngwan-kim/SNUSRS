"""Calibration endpoints."""
import asyncio
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from calibration.calib_engine import (
    new_job, get_job,
    measure_pedestal, measure_pulser_dac, measure_threshold_dac,
    run_threshold, run_scurve, run_latency,
)

router = APIRouter(prefix="/api/calib", tags=["calib"])


class FECRequest(BaseModel):
    fec_cfg: dict


class ThresholdRequest(BaseModel):
    fec_cfg: dict
    mode: str = "measure"    # "measure" | "calibrate"
    delta_mv: float = 10.0   # target above pedestal (calibrate mode only)


class ScurveRequest(BaseModel):
    fec_cfg: dict
    params: dict = {}


class LatencyRequest(BaseModel):
    fec_cfg: dict
    latency_type: str = "reset"   # "reset" | "tp"
    channel: int = -1
    threshold: int = -1


# ── Fast (synchronous) calibrations ──────────────────────────────────────────

@router.post("/pedestal")
async def pedestal(req: FECRequest):
    return await measure_pedestal(req.fec_cfg)


@router.post("/pulser_dac")
async def pulser_dac(req: FECRequest):
    return await measure_pulser_dac(req.fec_cfg)


@router.post("/threshold_dac")
async def threshold_dac(req: FECRequest):
    return await measure_threshold_dac(req.fec_cfg)


# ── Slow (background job) calibrations ───────────────────────────────────────

@router.post("/threshold")
async def threshold(req: ThresholdRequest):
    jid = new_job()
    asyncio.create_task(run_threshold(jid, req.fec_cfg, req.mode, req.delta_mv))
    return {"job_id": jid}


@router.post("/scurve")
async def scurve(req: ScurveRequest):
    jid = new_job()
    asyncio.create_task(run_scurve(jid, req.fec_cfg, req.params))
    return {"job_id": jid}


@router.post("/latency")
async def latency(req: LatencyRequest):
    jid = new_job()
    asyncio.create_task(run_latency(jid, req.fec_cfg, req.latency_type,
                                    req.channel, req.threshold))
    return {"job_id": jid}


# ── Job polling ───────────────────────────────────────────────────────────────

@router.get("/job/{job_id}")
async def job_status(job_id: str):
    job = get_job(job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    return job
