"""Server-side filesystem browser — lets the frontend pick a save path."""
from pathlib import Path
from fastapi import APIRouter, Query

router = APIRouter(prefix="/api/fs", tags=["fs"])


@router.get("/ls")
def fs_ls(path: str = Query(default=None)):
    p = Path(path).expanduser().resolve() if path else Path.home()
    if not p.exists() or not p.is_dir():
        p = Path.home()

    entries = []
    try:
        for child in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            try:
                is_dir = child.is_dir()
                entries.append({
                    "name":   child.name,
                    "is_dir": is_dir,
                    "size":   child.stat().st_size if not is_dir else None,
                })
            except (PermissionError, OSError):
                pass
    except PermissionError:
        entries = []

    return {
        "path":    str(p),
        "parent":  str(p.parent) if str(p) != str(p.parent) else None,
        "entries": entries,
        "home":    str(Path.home()),
    }
