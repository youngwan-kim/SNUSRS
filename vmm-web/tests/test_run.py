"""The run sequence against the simulated FEC. Every ending must leave ACQ off and the file closed."""
import json
import stat
import struct
import sys

import debug_packet
import pytest
from conftest import DATA_PORT, activate, wait_until
from run.recorder import CaptureRecorder
from sim.fec_simulator import PORT_VMMAPP, PORT_VMMASIC


def start(client, **kw):
    return client.post("/api/run/start", json={"run_type": "cosmic", "subrun_length_s": 1, **kw})


def run_state(client):
    return client.get("/api/state").json()["run"]


def wait_end(client, timeout=30):
    wait_until(lambda: not run_state(client)["active"], timeout)
    return run_state(client)


def read_counters(path):
    """Frame counters in a recorded file. Fails if the file is not complete."""
    return [struct.unpack(">I", debug_packet.extract_udp(link, packet, DATA_PORT)[:4])[0]
            for link, packet in debug_packet.open_capture(str(path))]


@pytest.fixture
def data(tmp_path):
    return tmp_path / "data"


def test_run_with_two_subruns(client, sim, config, data):
    sim.loop = True
    activate(client, config)
    assert start(client, n_subruns=2, comment="first").json() == {"run": 1}
    assert client.post("/api/acq/stop").status_code == 409      # no manual commands during a run
    assert client.post("/api/fec/reset").status_code == 409
    assert activate(client, config).status_code == 409
    assert start(client).status_code == 409
    state = wait_end(client)
    assert (state["status"], state["message"], state["next_run"]) == ("completed", None, 2)
    assert not sim.acq_on

    folder = data / "cosmic" / "Run_0001"
    info = json.loads((folder / "run.json").read_text())
    assert json.loads((folder / "config.json").read_text()) == config
    assert "Run 1 completed" in (folder / "run.log").read_text()
    assert (info["comment"], len(info["subruns"])) == ("first", 2)
    counters = [read_counters(folder / s["file"]) for s in info["subruns"]]
    assert counters[0] + counters[1] == list(range(sim.sent_frames))
    for recorded, subrun in zip(counters, info["subruns"]):
        assert len(recorded) == subrun["packets"] == subrun["frames"] > 100
        assert subrun["lost_frames"] == 0 and subrun["hits"] > 0
        assert (folder / subrun["file"]).stat().st_size == subrun["bytes"]
    assert client.get("/api/run/list").json()[0]["run"] == 1


def test_stop_during_a_subrun(client, sim, config, data):
    activate(client, config)
    start(client, subrun_length_s=0)
    wait_until(lambda: sim.sent_frames > 20)
    assert run_state(client)["state"] == "taking data"
    client.post("/api/run/stop")
    assert wait_end(client)["status"] == "stopped"
    assert not sim.acq_on
    info = client.get("/api/run/list").json()[0]
    assert len(read_counters(data / "cosmic/Run_0001" / info["subruns"][0]["file"])) == sim.sent_frames


def test_configuration_error_locks_until_acknowledged(client, sim, config):
    activate(client, config)
    sim.mute.add(PORT_VMMASIC)
    start(client)
    state = wait_end(client)
    assert state["status"] == "error" and "configuration failed" in state["message"]
    assert not sim.acq_on
    assert start(client).status_code == client.post("/api/fec/configure").status_code == 409
    sim.mute.clear()
    client.post("/api/run/acknowledge")
    assert start(client).json() == {"run": 2}
    assert wait_end(client)["status"] == "completed"


def test_error_at_acq_on(client, sim, config, monkeypatch):
    activate(client, config)
    original = sim._execute

    def lose_acq_on(port, data):
        value = original(port, data)
        pair = data[16:24]
        (sim.mute.add if pair == struct.pack(">II", 15, 1) else sim.mute.discard)(PORT_VMMAPP)
        return value
    monkeypatch.setattr(sim, "_execute", lose_acq_on)
    start(client)
    assert "could not be started" in wait_end(client)["message"]
    assert not sim.acq_on
    assert len(client.get("/api/run/list").json()[0]["subruns"]) == 1


def test_unconfirmed_acq_off(client, sim, config, data):
    activate(client, config)
    start(client, subrun_length_s=0)
    wait_until(lambda: sim.sent_frames > 5)
    sim.mute.add(PORT_VMMAPP)
    client.post("/api/run/stop")
    state = wait_end(client)
    assert state["status"] == "error" and "press Stop ACQ" in state["message"]
    assert client.get("/api/state").json()["acq_running"]
    subrun = client.get("/api/run/list").json()[0]["subruns"][0]
    assert read_counters(data / "cosmic/Run_0001" / subrun["file"])     # closed all the same
    sim.mute.clear()
    assert client.post("/api/acq/stop").json()["ok"]                    # allowed before acknowledging
    assert not client.get("/api/state").json()["acq_running"]


def test_write_error_ends_the_run(client, sim, config, monkeypatch):
    import run.recorder

    def disk_full(*_):
        raise OSError("No space left on device")
    activate(client, config)
    monkeypatch.setattr(run.recorder, "packet_block", disk_full)
    start(client, subrun_length_s=0)
    assert "No space left" in wait_end(client)["message"]
    assert not sim.acq_on


def test_full_disk_prevents_the_start(client, config, monkeypatch):
    import run.controller
    activate(client, config)
    monkeypatch.setattr(run.controller, "MIN_FREE_BYTES", 10 ** 18)
    r = start(client)
    assert r.status_code == 409 and "GB free" in r.json()["detail"]


def test_server_shutdown_ends_the_run(app, sim, config):
    from fastapi.testclient import TestClient
    from run import store
    with TestClient(app, client=("127.0.0.1", 1)) as c:
        c.headers["X-Control-Token"] = c.post("/api/control/take", json={}).json()["token"]
        activate(c, config)
        start(c, subrun_length_s=0)
        wait_until(lambda: sim.acq_on)
    assert not sim.acq_on
    assert store.list_runs()[0]["status"] == "stopped"


def test_interrupted_run_is_found_at_the_next_start(app, sim, config, data):
    from fastapi.testclient import TestClient
    folder = data / "beam" / "Run_0007"
    folder.mkdir(parents=True)
    (folder / "run.json").write_text(json.dumps({"run": 7, "run_type": "beam", "status": "running",
                                                 "config_name": "x.json", "subruns": []}))
    (folder / "config.json").write_text(json.dumps(config))
    with TestClient(app, client=("127.0.0.1", 1)) as c:
        c.headers["X-Control-Token"] = c.post("/api/control/take", json={}).json()["token"]
        state = c.get("/api/state").json()
        assert state["acq_running"] and "Run 7 was interrupted" in state["run"]["message"]
        assert state["run"]["next_run"] == 8 and state["run"]["settings"]["run_type"] == "beam"
        assert c.post("/api/acq/stop").json()["ok"]
        assert c.get("/api/run/list").json()[0]["status"] == "interrupted"


def test_run_numbers_are_never_reused(client, sim, config):
    activate(client, config)
    assert start(client, run=12).json() == {"run": 12}
    wait_end(client)
    assert start(client, run=12, run_type="other").status_code == 409
    assert run_state(client)["next_run"] == 13


@pytest.mark.parametrize("bad", [{"run_type": "../x"}, {"run_type": ""}, {"subrun_length_s": -1},
                                 {"n_subruns": 0}, {"subrun_length_s": 0, "n_subruns": 2}, {"run": 0}])
def test_invalid_settings(client, config, bad):
    activate(client, config)
    assert start(client, **bad).status_code == 409


def test_run_needs_a_configuration(client):
    assert start(client).status_code == 409


# ── external capture programs, replaced by a script ──────────────────────────

def fake_program(tmp_path, body):
    path = tmp_path / "tcpdump"
    path.write_text(f"#!{sys.executable}\nimport signal, sys, time\n{body}\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


WORKING = """
def end(*_):
    print("42 packets captured\\n42 packets received by filter\\n3 packets dropped by kernel",
          file=sys.stderr)
    sys.exit(0)
signal.signal(signal.SIGINT, end)
open(sys.argv[sys.argv.index("-w") + 1], "wb").write(b"x" * 100)
print("tcpdump: listening on eth0", file=sys.stderr, flush=True)
"""


@pytest.fixture
def use_program(monkeypatch):
    import run.recorder
    from core.settings import settings

    def use(path):
        monkeypatch.setattr(run.recorder, "_search_path", lambda: str(path.parent))
        monkeypatch.setattr(settings, "interface", "eth0")
    return use


def test_capture_program(client, sim, config, tmp_path, use_program):
    use_program(fake_program(tmp_path, WORKING + "while True: time.sleep(0.1)"))
    activate(client, config)
    start(client)
    assert wait_end(client)["status"] == "completed"
    subrun = client.get("/api/run/list").json()[0]["subruns"][0]
    assert (subrun["recorder"], subrun["bytes"], subrun["packets"], subrun["dropped"]) \
        == ("tcpdump", 100, 42, 3)


def test_capture_program_without_permission(client, sim, config, tmp_path, use_program):
    use_program(fake_program(tmp_path, 'sys.exit("tcpdump: You do not have permission to capture")'))
    activate(client, config)
    start(client)
    assert wait_end(client)["status"] == "completed"
    assert client.get("/api/run/list").json()[0]["subruns"][0]["recorder"] == "built-in"


def test_capture_program_that_dies(client, sim, config, tmp_path, use_program):
    use_program(fake_program(tmp_path, WORKING + "time.sleep(1); sys.exit('tcpdump: disk broken')"))
    activate(client, config)
    start(client, subrun_length_s=0)
    assert "disk broken" in wait_end(client)["message"]
    assert not sim.acq_on


def test_capture_summaries():
    assert CaptureRecorder.parse_summary(
        "Packets captured: 10\nPackets received/dropped on interface 'eth1': 1200/7 "
        "(pcap:7/dumpcap:0/flushed:0/ps_ifdrop:0) (99.4%)") == {"packets": 1200, "dropped": 7}
    assert CaptureRecorder.parse_summary("killed") == {"packets": None, "dropped": None}
