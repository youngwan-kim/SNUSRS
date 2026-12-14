import os
import sys
import time
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1]
# Own ports, so that the tests can run next to a server or simulator
PORT_OFFSET, DATA_PORT = 20000, 26006
os.environ.update(SNUSRS_PORT_OFFSET=str(PORT_OFFSET), SNUSRS_DATA_PORT=str(DATA_PORT),
                  SNUSRS_REPLY_PORT="26107", SNUSRS_REPLY_TIMEOUT="0.3", SNUSRS_RECORDER="auto",
                  SNUSRS_KEEP_AWAKE="0", SNUSRS_CONVERT="")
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


@pytest.fixture
def sim(frames):
    from sim.fec_simulator import FecSimulator
    simulator = FecSimulator(frames, loop=False, data_port=DATA_PORT, port_offset=PORT_OFFSET)
    yield simulator
    simulator.close()


@pytest.fixture
def chips():
    """Like sim, but with simulated chips instead of recorded data."""
    from sim.fec_simulator import FecSimulator
    simulator = FecSimulator(data_port=DATA_PORT, port_offset=PORT_OFFSET)
    yield simulator
    simulator.close()


@pytest.fixture
def app(request, tmp_path, monkeypatch):
    """The application with fresh state and its files in a temporary folder."""
    if "chips" not in request.fixturenames:
        request.getfixturevalue("sim")
    import calibration.controller
    import acquisition.archive
    import acquisition.strips
    import core.auth
    import core.command_log
    import core.events
    import core.housekeeping
    import core.keep_awake
    import core.notify
    import main
    import run.processing
    import run.controller
    from acquisition.monitor import get_monitor
    from core.settings import settings
    from core.state import daq
    monkeypatch.setattr(settings, "config_dir", tmp_path / "configs")
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "password_file", tmp_path / "password.json")
    monkeypatch.setattr(run.controller, "PAUSE_S", 0.1)
    daq.__init__()
    run.controller.run.__init__()
    core.auth.access.__init__()
    calibration.controller.calibration.__init__()
    core.housekeeping.housekeeping.__init__()
    core.keep_awake.keep_awake.__init__()
    acquisition.strips.strips.__init__()
    acquisition.archive.reference.__init__()
    acquisition.archive.cache.clear()
    core.notify.notifier.__init__()
    core.events.events.listeners.clear()
    core.command_log.command_log.close()
    core.command_log.command_log.__init__()
    run.processing.processor.__init__()
    monkeypatch.setattr(core.housekeeping, "TICK_S", 0.05)
    monkeypatch.setattr(core.housekeeping, "RETRY_S", 0.1)
    yield main.app
    get_monitor().stop()


@pytest.fixture
def client(app):
    """A client on the DAQ PC that has control."""
    from fastapi.testclient import TestClient
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        c.headers["X-Control-Token"] = c.post("/api/control/take", json={"name": "test"}).json()["token"]
        yield c


def activate(client, config, **extra):
    return client.put("/api/config/active", json={"config": config, "name": "test.json", **extra})


def wait_until(condition, timeout=10):
    end = time.time() + timeout
    while not condition():
        assert time.time() < end, "timed out"
        time.sleep(0.05)
