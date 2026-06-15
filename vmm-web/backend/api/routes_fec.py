"""FEC control endpoints — configure, ping, link status, reset, I2C."""
import asyncio
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from fec.socket import get_fec_socket
from fec.config_module import FECController
from fec.i2c import read_adc_mv, mv_to_temperature

router = APIRouter(prefix="/api/fec", tags=["fec"])


def _controller(fec_cfg: dict) -> FECController:
    return FECController(fec_cfg, get_fec_socket())


class FECRequest(BaseModel):
    fec_cfg: dict


class ConfigureRequest(BaseModel):
    fec_cfg: dict
    clock_source: int = 2


@router.post("/ping")
async def ping_fec(req: FECRequest):
    ok = await _controller(req.fec_cfg).ping()
    return {"ok": ok, "ip": req.fec_cfg.get("ip_fec")}


@router.post("/link_status")
async def link_status(req: FECRequest):
    return await _controller(req.fec_cfg).check_link_status()


@router.post("/configure")
async def configure(req: ConfigureRequest):
    results = await _controller(req.fec_cfg).configure_all(req.clock_source)
    ok = all(results.values())
    return {"ok": ok, "details": results}


@router.post("/reset")
async def reset_fec(req: FECRequest):
    ok = await _controller(req.fec_cfg).reset_fec()
    return {"ok": ok}


class I2CRequest(BaseModel):
    fec_cfg: dict


@router.post("/i2c_status")
async def i2c_status(req: I2CRequest):
    """Read temperature (TDO), PDO, and MO ADC channels for every VMM in the config."""
    fec_ip = req.fec_cfg.get("ip_fec", "")
    results = {}
    loop = asyncio.get_event_loop()

    for hyb in req.fec_cfg.get("hybrids", []):
        hi = hyb.get("hybrid", 0)
        for vi in range(2):
            vkey = f"vmm{vi}"
            if vkey not in hyb:
                continue
            label = f"fec{req.fec_cfg.get('fec',0)}_hyb{hi}_{vkey}"
            raw_mv = await loop.run_in_executor(
                None, read_adc_mv, fec_ip, hi, vi, 100
            )
            temp_c = round(mv_to_temperature(raw_mv), 1) if raw_mv is not None else None
            results[label] = {"raw_mv": raw_mv, "temp_c": temp_c}


    return {"ok": True, "readings": results}
