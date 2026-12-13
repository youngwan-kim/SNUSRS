"""Housekeeping: firmware and IDs, temperatures, data checks and alarms."""
import json
import time

from conftest import activate, wait_until

RUN = {"run_type": "test", "subrun_length_s": 0, "n_subruns": 1}
HOT_MV, WARM_MV, NORMAL_MV = 586, 605, 660      # 75.1, 64.9 and 35.1 °C


def noisy(config):
    """Thresholds a few mV above the pedestals, so that the simulated chips send noise hits."""
    for vmm in ("vmm0", "vmm1"):
        config["fecs"][0]["hybrids"][0][vmm]["sdt"] = 192
    return config


def state(client):
    return client.get("/api/state").json()


def housekeeping(client):
    return state(client)["housekeeping"]


def set_limits(client, **changes):
    r = client.put("/api/housekeeping/limits", json={**housekeeping(client)["limits"], **changes})
    assert r.status_code == 200, r.text


def read_now(client):
    before = housekeeping(client)["last_read"]
    assert client.post("/api/housekeeping/read").json()["ok"]
    wait_until(lambda: housekeeping(client)["last_read"] != before)


def run_ended(client):
    return not state(client)["run"]["active"]


def test_link_check_reads_firmware_and_hybrid_ids(client, config, chips):
    activate(client, config)
    assert client.post("/api/fec/link_status").json()["ok"]
    fec = state(client)["fecs"]["2"]
    assert fec["system"] == {"firmware": "00010203", "mac": "00504f112233",
                             "ip": "127.0.0.1", "daq_ip": "127.0.0.1"}
    assert fec["hybrid_info"] == {"0": {"firmware": "48594201", "geo": 0,
                                        "id": "10000004100000081000000c10000010"}}
    reads = [d for port, d in chips.received if port == 6007]
    assert len(reads) == 1 and reads[0][8] == 0xBB
    # read once only
    client.post("/api/fec/link_status")
    assert len([d for port, d in chips.received if port == 6007]) == 1


def test_temperature_alarm_blocks_runs_until_acknowledged(client, config, chips):
    activate(client, config)
    assert client.post("/api/fec/configure").json()["ok"]
    chips.detector.chip(0).temperature_mv = HOT_MV
    read_now(client)
    assert set(client.get("/api/housekeeping/history").json()) == {"2.0.0", "2.0.1"}
    [alarm] = housekeeping(client)["alarms"]
    assert alarm["level"] == "error" and "VMM 0 at 75.1 °C" in alarm["text"]
    assert housekeeping(client)["blocking"]

    r = client.post("/api/run/start", json=RUN)
    assert r.status_code == 409 and "Acknowledge the alarms" in r.json()["detail"]

    # acknowledged, but still too hot: shown until it is cool again
    client.post("/api/housekeeping/acknowledge")
    [alarm] = housekeeping(client)["alarms"]
    assert alarm["acknowledged"] and alarm["active"] and not housekeeping(client)["blocking"]
    chips.detector.chip(0).temperature_mv = NORMAL_MV
    read_now(client)
    assert housekeeping(client)["alarms"] == []


def test_warning_and_latching(client, config, chips):
    activate(client, config)
    client.post("/api/fec/configure")
    chips.detector.chip(1).temperature_mv = WARM_MV
    read_now(client)
    [alarm] = housekeeping(client)["alarms"]
    assert alarm["level"] == "warning" and not housekeeping(client)["blocking"]
    # the cause goes away, the alarm stays until acknowledged
    chips.detector.chip(1).temperature_mv = NORMAL_MV
    read_now(client)
    [alarm] = housekeeping(client)["alarms"]
    assert not alarm["active"]
    client.post("/api/housekeeping/acknowledge")
    assert housekeeping(client)["alarms"] == []


def test_lost_link_and_silent_fec(client, config, chips):
    activate(client, config)
    client.post("/api/fec/configure")
    chips.links = 0
    read_now(client)
    [alarm] = housekeeping(client)["alarms"]
    assert alarm["level"] == "error" and "hybrid 0: link lost" in alarm["text"]
    chips.mute.add(6600)
    read_now(client)
    assert any(a["text"] == "FEC 2 does not answer" for a in housekeeping(client)["alarms"])


def test_run_records_hardware_and_temperatures(client, config, chips, tmp_path):
    activate(client, noisy(config))
    client.post("/api/fec/link_status")
    set_limits(client, interval_s=5)
    r = client.post("/api/run/start", json={**RUN, "subrun_length_s": 2})
    assert r.status_code == 200, r.text
    wait_until(lambda: run_ended(client))
    folder = tmp_path / "data" / "test" / "Run_0001"
    info = json.loads((folder / "run.json").read_text())
    assert info["status"] == "completed"
    assert info["hardware"]["2"]["system"]["firmware"] == "00010203"
    lines = (folder / "housekeeping.csv").read_text().splitlines()
    assert lines[0] == "time,vmm,temperature_c,monitor_mv" and len(lines) >= 3
    assert housekeeping(client)["data"]["2"]["frames"] > 0


def test_no_data_alarm_stops_the_run(client, config, sim, tmp_path):
    """The sample capture lasts one second."""
    activate(client, config)
    set_limits(client, mode="off", no_data_s=0.5, stop_run=True)
    assert client.post("/api/run/start", json=RUN).status_code == 200
    wait_until(lambda: run_ended(client))
    run = state(client)["run"]
    assert "Stopped by an alarm: No data from FEC 2" in run["message"]
    info = json.loads((tmp_path / "data" / "test" / "Run_0001" / "run.json").read_text())
    assert info["status"] == "stopped" and "No data" in info["message"]
    # the cause is gone with the acquisition, but the alarm waits for somebody
    [alarm] = housekeeping(client)["alarms"]
    assert not alarm["active"] and housekeeping(client)["blocking"]


def test_no_data_alarm_without_stopping(client, config, sim):
    activate(client, config)
    set_limits(client, mode="off", no_data_s=0.5)
    client.post("/api/run/start", json=RUN)
    wait_until(lambda: housekeeping(client)["alarms"])
    assert state(client)["run"]["active"]
    client.post("/api/run/stop")
    wait_until(lambda: run_ended(client))
    assert state(client)["run"]["message"] is None


def test_lost_frames_warning(client, config, chips):
    activate(client, noisy(config))
    set_limits(client, mode="off", interval_s=5)
    client.post("/api/run/start", json=RUN)
    wait_until(lambda: housekeeping(client)["data"]["2"]["frames"] > 0)
    time.sleep(0.3)         # after the first check, which takes the counts at ACQ on
    chips.counter += 7
    wait_until(lambda: housekeeping(client)["alarms"], timeout=15)
    [alarm] = housekeeping(client)["alarms"]
    assert alarm["level"] == "warning" and alarm["text"] == "FEC 2 lost 7 frames in 5 s"
    client.post("/api/run/stop")
    wait_until(lambda: run_ended(client))


def test_limits_are_checked_kept_and_need_control(client, app, tmp_path):
    r = client.put("/api/housekeeping/limits", json={**housekeeping(client)["limits"],
                                                     "temp_warning_c": 80, "temp_error_c": 70})
    assert r.status_code == 422
    set_limits(client, temp_error_c=65, mode="always")
    saved = json.loads((tmp_path / "data" / "housekeeping.json").read_text())
    assert saved["temp_error_c"] == 65 and saved["mode"] == "always"

    from fastapi.testclient import TestClient
    viewer = TestClient(app, client=("10.0.0.9", 50000))
    assert viewer.put("/api/housekeeping/limits", json=saved).status_code == 403
    assert viewer.post("/api/housekeeping/acknowledge").status_code == 403
