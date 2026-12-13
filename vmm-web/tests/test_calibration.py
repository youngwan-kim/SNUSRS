"""Calibrations against simulated chips whose true values are known."""
import copy
import json

import numpy as np
import pytest

import calibration.bench
from calibration.controller import calibration as job
from calibration.fit import fit_scurve, scurve
from conftest import activate, wait_until
from core.settings import settings
from core.state import daq
from sim.chips import TRUE_RESET_LATENCY, TRUE_TP_LATENCY
from sim.fec_simulator import PORT_I2C, PORT_VMMAPP, PORT_VMMASIC


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(calibration.bench, "SETTLE_S", 0)
    monkeypatch.setattr(calibration.bench, "DRAIN_S", 0.05)
    monkeypatch.setattr("fec.i2c._ADS1115_CONV_WAIT_S", 0)


@pytest.fixture
def ready(client, chips, config):
    """Configured, with trims and one channel masked by the user."""
    for index in (0, 1):
        vmm = config["fecs"][0]["hybrids"][0][f"vmm{index}"]
        vmm["st"] = 2                                   # peaking time, not the channel register
        vmm.update({f"channel{ch:02d}": {"sd": 10, "sm": int(ch == 7)} for ch in range(64)})
    activate(client, config)
    assert client.post("/api/fec/configure").json()["ok"]
    return config


def start(client, kind, **params):
    return client.post("/api/calib/start", json={"kind": kind, "params": params})


def run(client, kind, **params):
    reply = start(client, kind, **params)
    assert reply.status_code == 200, reply.text
    wait_until(lambda: not job.active, 60)
    state = client.get("/api/state").json()["calib"]
    assert state["message"] is None, state["message"]
    return client.get("/api/calib/result").json()["result"]


def last_words(chips):
    return {n: dict(c.words) for n, c in chips.detector.chips.items()}


def test_fit_finds_the_parameters():
    x = np.arange(60.0)
    noise = np.random.default_rng(0).normal(0, 0.05, 60)
    for rising in (False, True):
        y = scurve(-x if rising else x, 10, -33 if rising else 33, 4, 0) + noise
        fit = fit_scurve(x, y, rising)
        assert fit["mean"] == pytest.approx(33, abs=5 * fit["mean_error"])
        assert fit["sigma"] == pytest.approx(4, abs=5 * fit["sigma_error"])
        assert 0 < fit["mean_error"] < 0.1
    assert fit_scurve(x, scurve(x, 10, 59, 4, 0), False) is None        # edge not complete
    assert fit_scurve(x, scurve(x, 10, 2, 4, 0), False) is None
    assert fit_scurve(x, np.zeros(60), False) is None


def test_fit_errors_are_realistic():
    rng, pulls = np.random.default_rng(3), []
    x = np.arange(71) * 0.801
    for _ in range(200):
        mean = rng.uniform(12, 45)
        rate = rng.binomial(100, np.clip(scurve(x, 1, mean, 2, 0), 0, 1)) / 100
        fit = fit_scurve(np.round(x), rate, False)      # the ADC has steps of 1 mV
        pulls.append((fit["mean"] - mean) / fit["mean_error"])
    assert 0.7 < np.std(pulls) < 1.5


def test_pedestal_and_threshold(client, chips, ready):
    before = last_words(chips)
    pedestals = run(client, "pedestal")["vmms"]
    assert [v["label"] for v in pedestals] == ["FEC 2 VMM 0", "FEC 2 VMM 1"]
    for n, vmm in enumerate(pedestals):
        assert np.allclose(vmm["pedestal"], chips.detector.chips[n].pedestal, atol=0.6)
    vmm, = run(client, "threshold", vmm="2.1")["vmms"]
    assert np.allclose(vmm["threshold"], chips.detector.chips[1].channel_threshold, atol=0.6)
    assert np.allclose(vmm["pedestal"], chips.detector.chips[1].pedestal, atol=0.6)
    assert last_words(chips) == before
    assert client.get("/api/state").json()["configured"]


def test_the_peaking_time_never_changes(client, chips, ready):
    chips.received.clear()
    run(client, "pedestal", vmm="2.0")
    run(client, "latency_tp", acq_ms=50)
    for port, data in chips.received:
        if port == PORT_VMMASIC:
            word69 = int.from_bytes(data[16 + 8 * 69 + 4:16 + 8 * 69 + 8], "big")
            assert word69 >> 14 & 3 == 2


def test_dac_measurements(client, chips, ready):
    chip = chips.detector.chips[0]
    for kind, slope, offset in (("pulser_dac", 0.796, 30.615), ("threshold_dac", 0.801, 25.182)):
        vmm = run(client, kind)["vmms"][0]
        expected = np.array(vmm["dac"]) * slope + offset + chip.dac_offset
        assert np.allclose(vmm["mv"], expected, atol=0.6)


def test_threshold_calibration(client, chips, ready):
    result = run(client, "threshold_mv", target_mv=30)
    assert daq.config == ready                      # nothing changes before Apply
    assert client.get("/api/state").json()["calib"]["can_apply"]
    assert client.post("/api/calib/apply").status_code == 200
    assert client.post("/api/calib/apply").status_code == 409
    assert client.post("/api/fec/configure").json()["ok"]
    for n, vmm in enumerate(result["vmms"]):
        chip = chips.detector.chips[n]
        above = chip.channel_threshold - chip.pedestal
        inside = [0 < t < 31 for t in vmm["trims"]]
        assert sum(inside) > 55
        assert np.all(np.abs(above - 30)[inside] < 1.7)     # two ADC readings, rounded to 1 mV
        assert chip.masked.nonzero()[0].tolist() == [7]     # the user's mask
    saved, = (settings.data_dir / "calibration").glob("*_threshold_mv.json")
    assert json.loads(saved.read_text())["changes"]


def test_noise_trim(client, chips, ready):
    for n in (0, 1):
        chip = chips.detector.chips[n]
        vmm = ready["fecs"][0]["hybrids"][0][f"vmm{n}"]
        vmm["sdt"] = round((215 - 25.182) / 0.801)          # 25–45 mV above the pedestals
        chip.noise[3], chip.noise[7], chip.noise[20] = 11, 50, 60
    activate(client, ready)
    vmm, = run(client, "noise_trim", vmm="2.0", acq_ms=100, mask=True)["vmms"]
    assert vmm["masked"] == [20] and vmm["still_noisy"] == []
    assert vmm["trims"][3] < 10 and vmm["trims"][20] == 0
    assert vmm["trims"][7] == 10                            # masked by the user, so not touched
    assert vmm["counts_before"][3] >= 10 > vmm["counts_after"][3]
    quiet = [ch for ch in range(64) if ch not in (3, 7, 20)]
    assert all(vmm["trims"][ch] == 10 for ch in quiet)
    client.post("/api/calib/apply")
    new = daq.config["fecs"][0]["hybrids"][0]
    assert [ch for ch in range(64) if new["vmm0"][f"channel{ch:02d}"]["sm"]] == [7, 20]
    assert new["vmm1"] == ready["fecs"][0]["hybrids"][0]["vmm1"]


@pytest.mark.parametrize("scan", ["threshold", "pulser"])
def test_scurve(client, chips, ready, scan):
    result = run(client, "scurve", vmm="2.1", scan=scan, acq_ms=100, width=70)
    chip = chips.detector.chips[1]
    fits, mv = result["fits"], result["mv"]
    assert fits[7] is None and result["masked"] == [7]
    if scan == "threshold":         # global threshold at which the channel threshold equals the pulse
        height = chip.pedestal + (0.728 * result["pulser_dac"] + 5) * chip.pulse_gain
        means = height - chip.threshold_spread + 10 * chip.trim_step
        sigmas = np.full(64, 2.0)
    else:                           # pulser voltage at which the pulse equals the channel threshold
        threshold = 0.801 * result["threshold_dac"] + 25.182 + chip.dac_offset \
            + chip.threshold_spread - 10 * chip.trim_step
        dac = ((threshold - chip.pedestal) / chip.pulse_gain - 5) / 0.728
        means = 0.796 * dac + 30.615 + chip.dac_offset
        sigmas = 2 / chip.pulse_gain / 0.728 * 0.796
    assert sum(f is not None for f in fits) > 40
    for ch in set(range(64)) - {7}:
        margin = min(means[ch] - min(mv), max(mv) - means[ch]) / sigmas[ch]
        assert fits[ch] or margin < 2.5, f"channel {ch} has a complete edge but no fit"
        if not fits[ch]:
            continue
        assert margin > 1
        assert fits[ch]["mean"] == pytest.approx(means[ch], abs=0.7)
        assert fits[ch]["sigma"] == pytest.approx(sigmas[ch], abs=0.6)
        assert fits[ch]["scale"] == pytest.approx(1, abs=0.15)
    assert np.median([f["scale"] for f in fits if f]) == pytest.approx(1, abs=0.02)     # pulses in kHz


@pytest.mark.parametrize("kind, register, true", [
    ("latency_reset", "latency_reset", TRUE_RESET_LATENCY), ("latency_tp", "tp_latency", TRUE_TP_LATENCY)])
def test_latency(client, chips, ready, kind, register, true):
    result = run(client, kind, acq_ms=50)
    assert result["fecs"][0]["best"] == true
    assert chips.registers[1] == 0                  # normal data format again
    client.post("/api/calib/apply")
    expected = copy.deepcopy(ready)
    expected["fecs"][0][register] = true
    assert daq.config == expected


def test_latency_out_of_range_is_not_applied(client, chips, ready, monkeypatch):
    monkeypatch.setattr("sim.chips.TRUE_TP_LATENCY", 90)
    assert run(client, "latency_tp", acq_ms=50)["fecs"][0]["best"] is None
    assert client.post("/api/calib/apply").status_code == 409


def test_stop_restores_the_configuration(client, chips, ready):
    before = last_words(chips)
    start(client, "scurve", vmm="2.0", acq_ms=5000)
    wait_until(lambda: chips.acq_on)
    assert client.post("/api/fec/ping").status_code == 409          # busy
    assert client.post("/api/run/start", json={
        "run_type": "test", "subrun_length_s": 1, "n_subruns": 1}).status_code == 409
    assert client.post("/api/calib/stop").status_code == 200
    wait_until(lambda: not job.active)
    assert not chips.acq_on and last_words(chips) == before
    state = client.get("/api/state").json()
    assert state["calib"]["message"] == "Stopped" and state["configured"] and not state["acq_running"]
    assert client.get("/api/calib/result").status_code == 404


def test_errors(client, chips, ready):
    chips.mute = {PORT_I2C}
    start(client, "pedestal")
    wait_until(lambda: not job.active, 30)
    assert "cannot be read" in job.message and daq.configured_revision == daq.revision
    chips.mute = {PORT_VMMASIC}
    start(client, "pedestal")
    wait_until(lambda: not job.active, 30)
    assert "no reply" in job.message and daq.configured_revision is None


def test_unconfirmed_acq_off_is_reported(client, chips, ready):
    start(client, "scurve", vmm="2.0", acq_ms=1000)
    wait_until(lambda: chips.acq_on)
    chips.mute = {PORT_VMMAPP}
    wait_until(lambda: not job.active, 30)
    assert "press Stop ACQ" in job.message and daq.acq_running
    chips.mute = set()
    assert client.post("/api/acq/stop").json()["ok"] and not daq.acq_running


def test_result_belongs_to_its_configuration(client, chips, ready):
    run(client, "threshold_mv", vmm="2.0")
    ready["fecs"][0]["tp_number"] = 5
    activate(client, ready)
    assert not client.get("/api/state").json()["calib"]["can_apply"]
    assert client.post("/api/calib/apply").status_code == 409


def test_invalid_requests(client, chips, ready):
    assert start(client, "nonsense").status_code == 404
    assert start(client, "scurve").status_code == 400                # no VMM
    assert start(client, "scurve", vmm="2.0", width=5).status_code == 400
    assert start(client, "pedestal", typo=1).status_code == 400
    assert client.post("/api/calib/stop").status_code == 409
    start(client, "pedestal", vmm="2.9")
    wait_until(lambda: not job.active)
    assert "not in the configuration" in job.message


def test_server_shutdown_ends_the_calibration(app, chips, ready, client):
    start(client, "scurve", vmm="2.0", acq_ms=5000)
    wait_until(lambda: chips.acq_on)
    client.__exit__(None, None, None)
    assert not chips.acq_on and not job.active
    client.__enter__()


def test_health_check(client, chips, ready):
    before = last_words(chips)
    first = run(client, "health", acq_ms=500)
    assert first["compared_with"] is None
    first_time = client.get("/api/calib/result").json()["time"]
    for v in first["vmms"]:
        assert v["masked"] == [7] and v["hits"][7] == 0
        assert (v["dead"], v["weak"], v["changed"]) == ([], [], [])
        assert v["median"] > 300 and v["settings"]["gain"] == 2
        means = [m for ch, m in enumerate(v["adc_mean"]) if ch != 7]
        assert 300 < min(means) and max(means) < 450     # pulse height above the pedestal, in the simulator
    assert last_words(chips) == before                  # the configuration was restored

    chip = chips.detector.chips[0]
    chip.dead[12] = True
    chip.pulse_gain[20] *= 1.4
    chip.pulse_gain[21] *= 1.05                         # within the 10 %
    second = run(client, "health", acq_ms=500)
    assert second["compared_with"] == first_time
    vmm0, vmm1 = second["vmms"]
    assert (vmm0["dead"], vmm0["newly_dead"], vmm0["weak"]) == ([12], [12], [])
    assert [c["channel"] for c in vmm0["changed"]] == [20]
    assert vmm0["changed"][0]["after"] > 1.2 * vmm0["changed"][0]["before"]
    assert vmm0["previous"]["hits"] == first["vmms"][0]["hits"]
    assert (vmm1["dead"], vmm1["changed"]) == ([], [])
    log = [e["message"] for e in client.get("/api/log").json()]
    assert "Health check: FEC 2 VMM 0: 1 dead, 1 changed charge" in log
    assert client.get("/api/state").json()["calib"]["can_apply"] is False


def test_health_check_without_pulses(client, chips, ready):
    for chip in chips.detector.chips.values():
        chip.dead[:] = True
    assert start(client, "health", acq_ms=200).status_code == 200
    wait_until(lambda: not job.active, 60)
    assert "No test pulse hits" in client.get("/api/state").json()["calib"]["message"]
