import os
import sys
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1]
os.environ["SNUSRS_REPLY_PORT"] = "16007"       # the simulated FEC uses 6007 on this machine
os.environ["SNUSRS_REPLY_TIMEOUT"] = "0.3"
sys.path[:0] = [str(WEB / "backend"), str(WEB), str(WEB.parent / "Scripts")]

# 200-packet sample shipped with vmmsc, expected next to SNUSRS
CAPTURE = Path(os.environ.get("SNUSRS_SAMPLE",
                              WEB.parents[1] / "vmmsc" / "srs_vmm3a.pcapng"))


@pytest.fixture(scope="session")
def frames():
    if not CAPTURE.exists():
        pytest.skip(f"sample capture not found: {CAPTURE}")
    from sim.fec_simulator import load_frames
    return load_frames(str(CAPTURE))


@pytest.fixture
def config():
    vmm = {"sg": 2, "sm5_sm0": 67, "sdt": 300, "sdp10": 300, "s10b": 1, "sbip": 1}
    return {"fecs": [{"fec": 2, "ip_fec": "127.0.0.1", "ip_daq": "127.0.0.1",
                      "hybrids": [{"hybrid": 0, "vmm0": dict(vmm), "vmm1": dict(vmm)}]}]}
