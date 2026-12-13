"""End-to-end tests of the HTTP interface against the simulated FEC."""
import struct
import time

import pytest
from fastapi.testclient import TestClient
from sim.fec_simulator import ADC_MV, PORT_VMMAPP, PORT_VMMASIC, FecSimulator


@pytest.fixture
def sim(frames):
    simulator = FecSimulator(frames, loop=False)
    yield simulator
    simulator.close()


@pytest.fixture
def client(sim, tmp_path, monkeypatch):
    import core.state
    import main
    from acquisition.monitor import get_monitor
    from core.settings import settings
    monkeypatch.setattr(settings, "config_dir", tmp_path)
    core.state.daq.__init__()
    with TestClient(main.app) as c:
        yield c
    get_monitor().stop()


def activate(client, config, **extra):
    return client.put("/api/config/active", json={"config": config, "name": "test.json", **extra})


def wait_until(condition, timeout=10):
    end = time.time() + timeout
    while not condition():
        assert time.time() < end, "timed out"
        time.sleep(0.05)


def test_full_sequence(client, sim, config):
    assert activate(client, config).status_code == 200
    assert client.post("/api/fec/link_status").json()["ok"]
    assert client.get("/api/state").json()["fecs"]["2"]["links"][0] == 5

    r = client.post("/api/acq/start")
    assert r.status_code == 409 and "Configure" in r.json()["detail"]
    assert client.post("/api/fec/configure").json()["ok"]
    assert [p for p, _ in sim.received].count(PORT_VMMASIC) == 2
    assert client.get("/api/state").json()["configured"]

    assert client.post("/api/acq/start").json()["ok"] and sim.acq_on
    assert client.post("/api/fec/configure").status_code == 409
    assert activate(client, {"fecs": [config["fecs"][0] | {"tp_number": 5}]}).status_code == 409
    wait_until(lambda: sim.sent_frames == 199)
    time.sleep(0.3)
    assert client.post("/api/acq/stop").json()["ok"] and not sim.acq_on

    snap = client.get("/api/acq/status").json()     # histograms stay after the stop
    assert (snap["running"], snap["total_hits"], snap["lost_frames"]) == (False, 292872, 0)


def test_failed_start_switches_acq_off(client, sim, config):
    activate(client, config)
    client.post("/api/fec/configure")
    sim.mute.add(PORT_VMMAPP)
    assert client.post("/api/acq/start").json() == {"ok": False}
    assert not sim.acq_on                           # ACQ off was sent although ACQ on got no reply
    assert not client.get("/api/state").json()["acq_running"]


def test_unconfirmed_stop_is_not_hidden(client, sim, config):
    activate(client, config)
    client.post("/api/fec/configure")
    client.post("/api/acq/start")
    sim.mute.add(PORT_VMMAPP)
    assert client.post("/api/acq/stop").json() == {"ok": False}
    assert client.get("/api/state").json()["acq_running"]
    assert client.post("/api/acq/stop?force=true").json()["ok"]
    state = client.get("/api/state").json()
    assert not state["acq_running"] and not state["configured"]


def test_failed_configuration(client, sim, config):
    activate(client, config)
    sim.mute.add(PORT_VMMASIC)
    assert client.post("/api/fec/configure").json() == {"ok": False}
    state = client.get("/api/state").json()
    assert not state["configured"] and state["fecs"]["2"]["hybrids"]["0"] == "error"


def test_two_clients_cannot_overwrite_each_other(client, config):
    revision = activate(client, config).json()["revision"]
    config["fecs"][0]["tp_number"] = 2
    assert activate(client, config, base_revision=revision).status_code == 200
    config["fecs"][0]["tp_number"] = 3
    assert activate(client, config, base_revision=revision).status_code == 409


def test_invalid_configs_are_refused(client, config):
    assert activate(client, {"fecs": []}).status_code == 409
    fec = config["fecs"][0]
    assert activate(client, {"fecs": [fec, fec]}).status_code == 409


def test_dac_sweep_restores_the_configuration(client, sim, config):
    activate(client, config)
    client.post("/api/fec/configure")
    before = [d[4:] for p, d in sim.received if p == PORT_VMMASIC]
    sim.received.clear()
    result = client.post("/api/calib/pulser_dac").json()
    assert set(result) == {"fec2_hyb0_vmm0", "fec2_hyb0_vmm1"}
    assert result["fec2_hyb0_vmm0"]["mv"] == [ADC_MV] * 11
    sent = [d[4:] for p, d in sim.received if p == PORT_VMMASIC]
    assert len(sent) == 24 and sent[11] == before[0] and sent[23] == before[1]


def test_temperature_is_only_reported_for_the_sensor(client, sim, config):
    config["fecs"][0]["hybrids"][0]["vmm1"]["sm5_sm0"] = 5
    activate(client, config)
    readings = client.post("/api/fec/i2c_status").json()["readings"]
    assert readings["fec2_hyb0_vmm0"]["temp_c"] is not None
    assert readings["fec2_hyb0_vmm1"] == {"signal": "Channel 5", "raw_mv": ADC_MV, "temp_c": None}


def test_config_files(client, config, tmp_path):
    activate(client, config)
    assert client.post("/api/config/save", json={"filename": "a.json"}).status_code == 200
    assert client.get("/api/config/list").json() == ["a.json"]
    assert client.post("/api/config/load", json={"filename": "a.json"}).json()["config"] == config
    for name in ("../a.json", "/etc/a.json", "a.txt", ".a.json"):
        assert client.post("/api/config/save", json={"filename": name}).status_code == 400
        assert client.post("/api/config/load", json={"filename": name}).status_code == 400


def test_disabled_calibrations(client, config):
    assert client.post("/api/calib/pedestal").status_code == 501


def test_browser_recording(client, sim, config, tmp_path):
    import debug_packet
    activate(client, config)
    client.post("/api/fec/configure")
    with client.websocket_connect("/api/acq/pcap/ws") as ws:
        data = ws.receive_bytes()
        client.post("/api/acq/start")
        for _ in range(199):
            data += ws.receive_bytes()
        client.post("/api/acq/stop")
    (tmp_path / "x.pcapng").write_bytes(data)
    counters = [struct.unpack(">I", debug_packet.extract_udp(l, p, 6006)[:4])[0]
                for l, p in debug_packet.open_capture(str(tmp_path / "x.pcapng"))]
    assert counters == list(range(199))
