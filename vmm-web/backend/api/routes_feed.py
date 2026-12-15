"""
Short status feeds for programs and terminals, open to everybody like the interface:

    /api/feed        JSON
    /api/feed.txt    one line, for  watch -n 2 curl -s http://daq-pc:8000/api/feed.txt
    /api/metrics     Prometheus text format, for Grafana
"""
import time

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from calibration.controller import calibration
from core.housekeeping import housekeeping
from core.state import daq
from run.controller import run

# The handlers are async, so they read the state in the event loop that changes it
router = APIRouter(prefix="/api", tags=["feed"])


def feed() -> dict:
    r = run.public()
    stats = daq.public()["stats"] or {}
    alarms = [a for a in housekeeping.alarms.values() if a["active"] or not a["acknowledged"]]
    temps = {k: v["temp_c"] for k, v in ((daq.readings or {}).get("values") or {}).items()
             if v.get("temp_c") is not None}
    if r["message"]:
        state = "error"
    elif r["active"]:
        state = "stopping" if r["stopping"] else r["state"]
    elif calibration.active:
        state = "calibrating"
    else:
        state = "acq on" if daq.acq_running else "idle"
    return {
        "time": round(time.time(), 1),
        "state": state,
        "run": r["run"] if r["active"] else None,
        "run_type": r["run_type"] if r["active"] else None,
        "subrun": r["subrun"] if r["active"] else None,
        "n_subruns": r["n_subruns"] if r["active"] else None,
        "elapsed_s": r["elapsed_s"],
        "acq_running": daq.acq_running,
        "hit_rate_hz": stats.get("hit_rate_hz", 0.0),
        "hits": stats.get("total_hits", 0),
        "frames": stats.get("total_frames", 0),
        "lost_frames": stats.get("lost_frames", 0),
        "file_bytes": r["file_bytes"],
        "write_rate_bytes_s": r["write_rate"],
        "disk_free_bytes": r["disk_free"],
        "time_left_s": round(r["time_left_s"]) if r["time_left_s"] is not None else None,
        "errors": sum(a["level"] == "error" for a in alarms),
        "warnings": sum(a["level"] == "warning" for a in alarms),
        "max_temperature_c": max(temps.values(), default=None),
        "temperatures_c": temps,
        "fecs": housekeeping.fec_data(),
        "message": r["message"],
    }


@router.get("/feed")
async def get_feed():
    return feed()


@router.get("/feed.txt", response_class=PlainTextResponse)
async def get_feed_text():
    f = feed()

    def size(n):
        return "-" if n is None else f"{n / 1e9:.2f}GB" if n >= 1e9 else f"{n / 1e6:.1f}MB"

    parts = [time.strftime("%H:%M:%S", time.localtime(f["time"])), f["state"].replace(" ", "_")]
    if f["run"] is not None:
        parts += [f"run={f['run']}", f"subrun={f['subrun'] + 1}/{f['n_subruns']}",
                  f"time={f['elapsed_s'] or 0:.0f}s", f"file={size(f['file_bytes'])}",
                  f"write={size(f['write_rate_bytes_s'])}/s"]
    parts += [f"rate={f['hit_rate_hz']:g}Hz", f"hits={f['hits']}", f"lost={f['lost_frames']}",
              f"disk_free={size(f['disk_free_bytes'])}"]
    if f["time_left_s"] is not None:
        parts.append(f"disk_full_in={f['time_left_s'] / 3600:.1f}h")
    parts += [f"alarms={f['errors']}E/{f['warnings']}W"]
    if f["max_temperature_c"] is not None:
        parts.append(f"tmax={f['max_temperature_c']:g}C")
    return " ".join(parts) + "\n"


def _label(value) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


@router.get("/metrics", response_class=PlainTextResponse)
async def get_metrics():
    f = feed()
    lines = []

    def metric(name, kind, help_text, samples):
        lines.extend([f"# HELP snusrs_{name} {help_text}", f"# TYPE snusrs_{name} {kind}"])
        for labels, value in samples:
            if value is None:
                continue
            tags = ",".join(f'{k}="{_label(v)}"' for k, v in labels.items())
            lines.append(f"snusrs_{name}{{{tags}}} {float(value):g}" if tags
                         else f"snusrs_{name} {float(value):g}")

    metric("run_active", "gauge", "1 while a run is going on", [({}, f["run"] is not None)])
    metric("run_number", "gauge", "Number of the run going on", [({}, f["run"])])
    metric("subrun", "gauge", "Subrun going on, from 0", [({}, f["subrun"])])
    metric("acq_running", "gauge", "1 while acquisition is on", [({}, f["acq_running"])])
    metric("error", "gauge", "1 while an error message waits to be acknowledged", [({}, bool(f["message"]))])
    metric("hit_rate_hz", "gauge", "Hits per second, all FECs", [({}, f["hit_rate_hz"])])
    metric("hits_total", "counter", "Hits since the histogram reset", [({}, f["hits"])])
    metric("frames_total", "counter", "Frames since the histogram reset", [({}, f["frames"])])
    metric("lost_frames_total", "counter", "Lost frames since the histogram reset", [({}, f["lost_frames"])])
    metric("file_bytes", "gauge", "Size of the subrun file being written", [({}, f["file_bytes"])])
    metric("write_rate_bytes", "gauge", "Bytes per second written to the subrun file",
           [({}, f["write_rate_bytes_s"] if f["run"] is not None else None)])
    metric("disk_free_bytes", "gauge", "Free space in the data folder", [({}, f["disk_free_bytes"])])
    metric("disk_time_left_seconds", "gauge", "Time until the disk is full at the present write rate",
           [({}, f["time_left_s"])])
    metric("alarms", "gauge", "Alarms not cleared or not acknowledged",
           [({"level": "error"}, f["errors"]), ({"level": "warning"}, f["warnings"])])
    metric("vmm_temperature_celsius", "gauge", "Last VMM temperature reading",
           [({"vmm": k}, v) for k, v in f["temperatures_c"].items()])
    metric("fec_frames_total", "counter", "Frames per FEC since the histogram reset",
           [({"fec": k}, v["frames"]) for k, v in f["fecs"].items()])
    metric("fec_lost_frames_total", "counter", "Lost frames per FEC since the histogram reset",
           [({"fec": k}, v["lost_frames"]) for k, v in f["fecs"].items()])
    return "\n".join(lines) + "\n"
