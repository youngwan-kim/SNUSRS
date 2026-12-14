"""Histograms saved with each subrun, the reference, the configuration history and the disk estimate."""
import copy
import json
import shutil

import pytest
from conftest import activate, wait_until
from fastapi.testclient import TestClient

RUN = {"run_type": "cosmic", "subrun_length_s": 1}


def run_and_wait(client, **kw):
    assert client.post("/api/run/start", json={**RUN, **kw}).status_code == 200
    wait_until(lambda: not client.get("/api/state").json()["run"]["active"], 30)
    return client.get("/api/state").json()["run"]


@pytest.fixture
def two_subruns(client, sim, config, tmp_path):
    sim.loop = True
    activate(client, config)
    assert run_and_wait(client, n_subruns=2)["status"] == "completed"
    folder = tmp_path / "data" / "cosmic" / "Run_0001"
    return json.loads((folder / "run.json").read_text()), folder


# ── histograms of past runs ────────────────────────────────────────────────────

def test_histograms_are_saved_with_each_subrun(client, two_subruns):
    info, folder = two_subruns
    subruns = info["subruns"]
    assert [s["histograms"] for s in subruns] == ["SubRun_000/histograms.npz", "SubRun_001/histograms.npz"]
    assert all((folder / s["histograms"]).stat().st_size > 1000 for s in subruns)

    whole = client.get("/api/acq/status", params={"run": 1}).json()
    parts = [client.get("/api/acq/status", params={"run": 1, "subrun": n}).json() for n in (0, 1)]
    live = client.get("/api/acq/status").json()
    assert whole["source"]["label"] == "Run 1" and parts[1]["source"]["label"] == "Run 1 subrun 1"
    assert whole["running"] is False and "source" not in live
    assert whole["total_hits"] == live["total_hits"] == subruns[0]["hits"] + subruns[1]["hits"]
    for part, s in zip(parts, subruns):
        assert part["total_hits"] == s["hits"] > 0
        assert (part["total_frames"], part["lost_frames"]) == (s["frames"], s["lost_frames"])
        assert sum(part["adc"]) == s["hits"]
        assert part["elapsed_s"] == pytest.approx(s["end"] - s["start"], abs=0.2)
    assert [a + b for a, b in zip(parts[0]["adc"], parts[1]["adc"])] == whole["adc"]
    assert whole["channels_per_vmm"].keys() == live["channels_per_vmm"].keys()

    channel = {"fec": 2, "vmm": 0, "channel": 10}
    spectra = [client.get("/api/acq/channel", params={**channel, "run": 1, "subrun": n}).json() for n in (0, 1)]
    total = client.get("/api/acq/channel", params={**channel, "run": 1}).json()
    assert spectra[0]["hits"] + spectra[1]["hits"] == total["hits"] > 0


def test_channel_check_of_a_run_uses_its_configuration(client, two_subruns, config):
    other = copy.deepcopy(config)
    other["fecs"][0]["hybrids"][0]["vmm0"]["sdt"] = 260
    other["fecs"][0]["ip_fec"] = "127.0.0.2"
    assert activate(client, other).status_code == 200
    result = client.get("/api/acq/channel_check", params={"run": 1}).json()
    assert any(v["hits"] > 0 for v in result["vmms"])


def test_unknown_runs_and_subruns(client, two_subruns):
    for params in ({"run": 7}, {"run": 1, "subrun": 5}, {"subrun": 0}):
        r = client.get("/api/acq/status", params=params)
        assert r.status_code == 409, params
    assert client.get("/api/acq/status", params={"run": 0}).status_code == 422


def test_subrun_without_histograms_of_the_one_before(client, two_subruns):
    info, folder = two_subruns
    (folder / info["subruns"][0]["histograms"]).unlink()
    r = client.get("/api/acq/status", params={"run": 1, "subrun": 1})
    assert r.status_code == 409 and "SubRun_000/histograms.npz is missing" in r.json()["detail"]
    assert client.get("/api/acq/status", params={"run": 1}).status_code == 200


# ── reference ──────────────────────────────────────────────────────────────────

def test_reference(client, app, two_subruns):
    info, _ = two_subruns
    assert client.get("/api/state").json()["reference"] is None
    assert client.get("/api/acq/status", params={"reference": True}).status_code == 409

    r = client.put("/api/acq/reference", json={"run": 1, "subrun": 0})
    assert r.status_code == 200 and r.json()["label"] == "Run 1 subrun 0"
    shown = client.get("/api/state").json()["reference"]
    assert (shown["run"], shown["subrun"], shown["hits"]) == (1, 0, info["subruns"][0]["hits"])
    ref = client.get("/api/acq/status", params={"reference": True}).json()
    assert ref["total_hits"] == info["subruns"][0]["hits"] and ref["source"]["kind"] == "reference"

    from acquisition.archive import reference
    reference.__init__()
    reference.load()                            # kept over a restart
    assert reference.info["label"] == "Run 1 subrun 0"

    live = client.put("/api/acq/reference", json={}).json()
    assert live["kind"] == "live" and live["hits"] == client.get("/api/acq/status").json()["total_hits"]

    with TestClient(app, client=("10.1.2.3", 50000)) as viewer:
        assert viewer.get("/api/acq/status", params={"reference": True}).status_code == 200
        assert viewer.put("/api/acq/reference", json={"run": 1}).status_code == 403
        assert viewer.delete("/api/acq/reference").status_code == 403
    assert client.delete("/api/acq/reference").status_code == 200
    assert client.get("/api/state").json()["reference"] is None


def test_reference_needs_hits(client, config):
    activate(client, config)
    client.post("/api/acq/reset_histograms")
    r = client.put("/api/acq/reference", json={})
    assert r.status_code == 409 and "no hits" in r.json()["detail"]


# ── configuration history ──────────────────────────────────────────────────────

def configure(client):
    assert client.post("/api/fec/configure").json()["ok"]


def test_configuration_history_and_diff(client, app, sim, config):
    activate(client, config)
    configure(client)
    configure(client)                           # the same again: not kept twice
    history = client.get("/api/config/history").json()["history"]
    assert [e["name"] for e in history] == ["test.json"]

    changed = copy.deepcopy(config)
    vmm = changed["fecs"][0]["hybrids"][0]["vmm1"]
    vmm["sdt"] = 280
    for ch in range(32):
        vmm.setdefault(f"channel{ch:02d}", {})["sd"] = 5
    vmm.setdefault("channel40", {})["sm"] = 1
    changed["fecs"][0]["hybrids"].append(copy.deepcopy(changed["fecs"][0]["hybrids"][0]) | {"hybrid": 1})
    activate(client, changed)
    configure(client)
    first, second = reversed(client.get("/api/config/history").json()["history"])

    r = client.get("/api/config/diff", params={"a": "history:" + first["id"], "b": "active"}).json()
    rows = {(c["where"], c["register"], c["channels"]): (c["a"], c["b"]) for c in r["changes"]}
    assert rows == {("FEC 2 hybrid 1", "", None): ("absent", "present"),
                    ("FEC 2 hybrid 0 VMM 1", "sdt", None): (300, 280),
                    ("FEC 2 hybrid 0 VMM 1", "sd", "0–31"): (None, 5),
                    ("FEC 2 hybrid 0 VMM 1", "sm", "40"): (None, 1)}
    assert client.get("/api/config/diff", params={"a": "active", "b": "history:" + second["id"]}).json()["changes"] == []

    with TestClient(app, client=("10.1.2.3", 50000)) as viewer:
        assert viewer.get("/api/config/history").status_code == 200
        assert viewer.post("/api/config/restore", json={"source": "history:" + first["id"]}).status_code == 403
    restored = client.post("/api/config/restore", json={"source": "history:" + first["id"]}).json()
    assert restored["config"] == config and restored["name"] == "test.json"

    for bad in ("history:../x.json", "file:nothing.json", "nonsense"):
        assert client.get("/api/config/diff", params={"a": bad, "b": "active"}).status_code in (400, 404), bad
    assert client.post("/api/config/restore", json={"source": "active"}).status_code == 400


def test_compare_with_a_run(client, two_subruns, config):
    runs = client.get("/api/config/history").json()["runs"]
    assert runs[0]["run"] == 1
    r = client.get("/api/config/diff", params={"a": "run:1", "b": "active"}).json()
    assert r["a"] == "run 1 (test.json)" and r["changes"] == []


# ── time until the disk is full ────────────────────────────────────────────────

def test_time_left(client, sim, config, monkeypatch):
    import run.controller
    sim.loop = True
    usage = shutil.disk_usage("/")
    monkeypatch.setattr(run.controller, "MIN_FREE_BYTES", 1000)
    monkeypatch.setattr(run.controller.shutil, "disk_usage", lambda path: usage._replace(free=20_000_000))
    activate(client, config)
    assert client.get("/api/state").json()["run"]["disk_free"] == 20_000_000
    first = client.get("/api/log").json()[-1]["id"]
    client.post("/api/run/start", json={**RUN, "subrun_length_s": 4})
    wait_until(lambda: client.get("/api/state").json()["run"]["time_left_s"] is not None)
    state = client.get("/api/state").json()["run"]
    assert state["time_left_s"] == pytest.approx((20_000_000 - 1000) / state["write_rate"], rel=0.05)
    feed = client.get("/api/feed").json()
    assert feed["time_left_s"] > 0 and "disk_full_in=" in client.get("/api/feed.txt").text
    wait_until(lambda: not client.get("/api/state").json()["run"]["active"], 30)
    warnings = [e["message"] for e in client.get("/api/log", params={"since": first}).json()
                if "disk will be full" in e["message"]]
    assert len(warnings) == 1
    assert client.get("/api/state").json()["run"]["time_left_s"] is None
