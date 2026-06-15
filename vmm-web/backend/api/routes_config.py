from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from config.manager import list_configs, load_config, save_config

router = APIRouter(prefix="/api/config", tags=["config"])


class SaveRequest(BaseModel):
    filename: str
    data: dict
    backup: bool = True


@router.get("/list")
def get_config_list():
    return list_configs()


@router.get("/{filename}")
def get_config(filename: str):
    try:
        return load_config(filename)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))


@router.post("/save")
def post_save_config(req: SaveRequest):
    try:
        saved = save_config(req.filename, req.data, req.backup)
        return {"saved": saved}
    except Exception as e:
        raise HTTPException(500, str(e))
