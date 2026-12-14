"""Command log, status feeds, keeping the PC awake and convertFile after each subrun."""
import stat
import sys

import pytest
from conftest import activate, wait_until
from fastapi.testclient import TestClient

RUN = {"run_type": "cosmic", "subrun_length_s": 1}


def state(client):
    return client.get("/api/state").json()


def wait_end(client, timeout=30):
    wait_until(lambda: not state(client)["run"]["active"], timeout)
    return state(client)["run"]


# ── command log ──────────────────────────────────────────────────────────────

def test_command_log_records_commands_and_replies(client, config, sim, tmp_path, monkeypatch):
    activate(client, config)
    assert client.post("/api/fec/link_status").json()["ok"]
    entries = client.get("/api/commands").json()
    assert [e["dir"] for e in entries[:2]] == ["send", "reply"]
    assert {e["port"] for e in entries} >= {"VMMAPP", "I2C", "FEC"}
    assert all(e["ip"] == "127.0.0.1" and len(e["hex"].replace(" ", "")) == 2 * e["size"] for e in entries)
    assert client.get("/api/commands", params={"since": entries[-1]["id"]}).json() == []

    from core.settings import settings
    monkeypatch.setattr(settings, "port_offset", 29000)     # nobody answers there
    client.post("/api/fec/link_status")
    last = client.get("/api/commands").json()[-1]
    assert last["dir"] in ("timeout", "error") and last["note"]

    files = list((tmp_path / "data" / "commands").glob("commands_*.log"))
    assert len(files) == 1
    lines = files[0].read_text().splitlines()
    assert len(lines) == len(entries) + 2
    assert " -> " in lines[0] and "VMMAPP" in lines[0] and " <- " in lines[1]


def test_command_log_can_be_switched_off(client, config, sim, monkeypatch):
    from core.settings import settings
    monkeypatch.setattr(settings, "command_log", False)
    activate(client, config)
    client.post("/api/fec/link_status")
    assert client.get("/api/commands").json() == []


# ── feeds ────────────────────────────────────────────────────────────────────

def test_feeds_during_a_run(client, config, sim):
    sim.loop = True
    activate(client, config)
    idle = client.get("/api/feed").json()
    assert (idle["state"], idle["run"], idle["errors"]) == ("idle", None, 0)
    client.post("/api/run/start", json={**RUN, "subrun_length_s": 3})
    wait_until(lambda: (f := client.get("/api/feed").json())["state"] == "taking data" and f["hits"] > 0)
    feed = client.get("/api/feed").json()
    assert (feed["state"], feed["run"], feed["subrun"], feed["acq_running"]) == ("taking data", 1, 0, True)
    assert feed["disk_free_bytes"] > 0 and feed["fecs"]["2"]["frames"] > 0

    text = client.get("/api/feed.txt").text
    assert text.endswith("\n") and "taking_data run=1 subrun=1/1" in text

    wait_until(lambda: client.get("/api/feed").json()["max_temperature_c"] is not None)     # read at the start
    metrics = client.get("/api/metrics")
    assert metrics.headers["content-type"].startswith("text/plain")
    values = {line.split(" ")[0]: float(line.split(" ")[1])
              for line in metrics.text.splitlines() if not line.startswith("#")}
    assert values["snusrs_run_active"] == 1 and values["snusrs_run_number"] == 1
    assert values["snusrs_hits_total"] > 0 and values['snusrs_fec_frames_total{fec="2"}'] > 0
    assert values['snusrs_alarms{level="error"}'] == 0
    assert values['snusrs_vmm_temperature_celsius{vmm="2.0.1"}'] == pytest.approx((725 - 660) / 1.85, abs=0.1)
    assert "tmax=35.1C" in client.get("/api/feed.txt").text
    wait_end(client)


def test_feed_needs_no_control(app):
    with TestClient(app, client=("10.1.2.3", 50000)) as viewer:
        assert viewer.get("/api/feed").json()["state"] == "idle"
        assert "snusrs_run_active 0" in viewer.get("/api/metrics").text


# ── keep awake ───────────────────────────────────────────────────────────────

def test_keeps_the_pc_awake_during_a_run(app, config, sim, monkeypatch):
    import core.keep_awake
    from core.settings import settings
    monkeypatch.setattr(settings, "keep_awake", True)
    monkeypatch.setattr(core.keep_awake, "CHECK_S", 0.05)
    monkeypatch.setattr(core.keep_awake, "_command", lambda: ["sleep", "60"])
    monkeypatch.setattr(sys, "platform", "linux")
    keeper = core.keep_awake.keep_awake
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        client.headers["X-Control-Token"] = client.post("/api/control/take", json={"name": "t"}).json()["token"]
        activate(client, config)
        assert not state(client)["keep_awake"]["held"]
        client.post("/api/run/start", json=RUN)
        wait_until(lambda: keeper._process is not None)
        process = keeper._process
        assert state(client)["keep_awake"] == {"enabled": True, "held": True, "method": "sleep",
                                               "problem": None}
        wait_end(client)
        wait_until(lambda: not keeper.held)
        assert process.returncode is not None
        log = [e["message"] for e in client.get("/api/log").json()]
        assert "Keeping the PC awake while taking data (sleep)" in log and "The PC may sleep again" in log


def test_says_so_when_the_pc_cannot_be_kept_awake(app, config, sim, monkeypatch):
    import core.keep_awake
    from core.settings import settings
    monkeypatch.setattr(settings, "keep_awake", True)
    monkeypatch.setattr(core.keep_awake, "CHECK_S", 0.05)
    monkeypatch.setattr(core.keep_awake, "_command", lambda: None)
    monkeypatch.setattr(sys, "platform", "linux")
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        client.headers["X-Control-Token"] = client.post("/api/control/take", json={"name": "t"}).json()["token"]
        activate(client, config)
        client.post("/api/run/start", json=RUN)
        wait_end(client)
        wait_until(lambda: not state(client)["keep_awake"]["held"])
        log = [e for e in client.get("/api/log").json() if "keep the PC awake" in e["message"]]
        assert len(log) == 1 and log[0]["level"] == "warning"


# ── convertFile ──────────────────────────────────────────────────────────────

@pytest.fixture
def convert(tmp_path, monkeypatch):
    """A stand-in for convertFile that writes <file>.root, or fails for files named in FAIL."""
    from core.settings import settings
    program = tmp_path / "convertFile"
    program.write_text(f"""#!{sys.executable}
import sys
args = sys.argv[1:]
print("args", args)
path = args[args.index("-f") + 1]
if "SubRun_001" in path and "fail" in args:
    print("Error: cannot read the geometry file")
    sys.exit(3)
open(path.replace(".pcapng", ".root"), "w").write("root")
""")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(settings, "convert_program", str(program))
    return program


def processing(client):
    return state(client)["processing"]


def test_converts_each_subrun_file(client, config, sim, convert, tmp_path):
    sim.loop = True
    assert processing(client)["program"] == str(convert)
    r = client.put("/api/processing", json={"enabled": True, "arguments": "-f {file} -tag run{run}.{subrun} -bc 44.4444"})
    assert r.status_code == 200
    activate(client, config)
    client.post("/api/run/start", json={**RUN, "n_subruns": 2})
    wait_end(client)
    wait_until(lambda: processing(client)["last"] and processing(client)["last"]["file"].startswith("Run_0001_SubRun_001")
               and processing(client)["current"] is None)
    folder = tmp_path / "data" / "cosmic" / "Run_0001"
    for n in (0, 1):
        files = list((folder / f"SubRun_{n:03d}").iterdir())
        assert sorted(f.suffix for f in files) == [".log", ".npz", ".pcapng", ".root"]   # npz: histograms
        log = next(f for f in files if f.name.endswith(".convert.log")).read_text()
        assert f"'-tag', 'run1.{n}'" in log
    last = processing(client)["last"]
    assert last["ok"] and last["message"] is None
    assert sum("Converted Run_0001" in e["message"] for e in client.get("/api/log").json()) == 2

    # again, with arguments that fail on the second file
    client.put("/api/processing", json={"enabled": False, "arguments": "-f {file} fail"})
    assert client.post("/api/processing/run/1").json() == {"files": 2}
    wait_until(lambda: processing(client)["waiting"] == 0 and processing(client)["current"] is None
               and not processing(client)["last"]["ok"])
    last = processing(client)["last"]
    assert last["message"] == "exit code 3: Error: cannot read the geometry file"
    assert client.post("/api/processing/run/7").status_code == 409


def test_processing_settings_are_checked_kept_and_need_control(client, app, tmp_path):
    for arguments, problem in (("-geo g.json", "must contain {file}"), ("-f {file} {geo}", "Unknown placeholder"),
                               ("-f '{file}", "Cannot split")):
        r = client.put("/api/processing", json={"enabled": True, "arguments": arguments})
        assert r.status_code == 422 and problem in r.text
    assert client.put("/api/processing", json={"enabled": True, "arguments": "-f {file}", "x": 1}).status_code == 422
    good = {"enabled": True, "arguments": "-f {file} -geo '/my geos/a.json'"}
    assert client.put("/api/processing", json=good).status_code == 200
    assert (tmp_path / "data" / "processing.json").exists()
    with TestClient(app, client=("10.1.2.3", 50000)) as viewer:
        assert viewer.put("/api/processing", json=good).status_code == 403
        assert viewer.post("/api/processing/run/1").status_code == 403

    from run.processing import Processor, expand
    fresh = Processor()
    fresh.load()
    assert fresh.settings.model_dump() == good
    assert expand(good["arguments"], file="/d/x.pcapng", name="x", folder="/d", run=1, subrun=0) == [
        "-f", "/d/x.pcapng", "-geo", "/my geos/a.json"]


def test_missing_program_is_reported(client, config, sim):
    from core.settings import settings
    settings.convert_program, old = "/nonexistent/convertFile", settings.convert_program
    try:
        client.put("/api/processing", json={"enabled": True, "arguments": "-f {file}"})
        assert processing(client)["program"] is None
        activate(client, config)
        client.post("/api/run/start", json=RUN)
        run = wait_end(client)
        assert run["status"] == "completed"
        assert any("/nonexistent/convertFile not found" in e["message"] for e in client.get("/api/log").json())
        assert client.post("/api/processing/run/1").status_code == 409
    finally:
        settings.convert_program = old
