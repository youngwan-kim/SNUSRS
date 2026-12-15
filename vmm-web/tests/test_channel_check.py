"""Noisy and dead channels from the live hits."""
import time

from conftest import activate, wait_until


def uniform_noise(chips, config, sdt=188):
    """Chips without spread, thresholds about 6 mV above the pedestals: a few kHz of noise per channel."""
    for vmm in ("vmm0", "vmm1"):
        config["fecs"][0]["hybrids"][0][vmm]["sdt"] = sdt
    return config


def take_data(client, chips, config, seconds=1.0):
    activate(client, config)
    assert client.post("/api/fec/configure").json()["ok"]
    for chip in chips.detector.chips.values():
        chip.pedestal[:] = 170
        chip.threshold_spread[:] = 0
        chip.dac_offset = 0
    yield
    assert client.post("/api/acq/start").json()["ok"]
    time.sleep(seconds)
    assert client.post("/api/acq/stop").json()["ok"]


def run(client, chips, config, change):
    steps = take_data(client, chips, config)
    next(steps)
    change()
    next(steps, None)


def test_finds_noisy_and_dead_channels(client, chips, config):
    def change():
        chip = chips.detector.chips[0]
        chip.noise[[5, 40]] = 4.0           # far more noise hits
        chip.dead[[9, 10]] = True
    config = uniform_noise(chips, config)
    config["fecs"][0]["hybrids"][0]["vmm1"]["channel33"] = {"sm": 1}
    run(client, chips, config, change)

    result = client.get("/api/acq/channel_check").json()
    vmm0, vmm1 = result["vmms"]
    assert (vmm0["fec"], vmm0["hybrid"], vmm0["chip"], vmm0["key"], vmm0["status"]) == (2, 0, 0, "1.0", "ok")
    assert vmm0["median"] > 100
    found = {c["channel"]: c["verdict"] for c in vmm0["channels"]}
    assert found == {5: "noisy", 40: "noisy", 9: "dead", 10: "dead"}
    assert all(c["ratio"] > 5 for c in vmm0["channels"] if c["verdict"] == "noisy")
    # the masked channel sends nothing, but is not reported as dead
    assert vmm1["masked"] == 1 and vmm1["channels"] == []
    assert (result["noisy"], result["dead"]) == (2, 2)

    strict = client.get("/api/acq/channel_check", params={"noisy_factor": 1000, "dead_fraction": 0}).json()
    assert strict["vmms"][0]["channels"] == []
    assert client.get("/api/acq/channel_check", params={"noisy_factor": 1}).status_code == 422


def test_too_few_hits_to_judge(client, chips, config):
    run(client, chips, uniform_noise(chips, config, sdt=192), lambda: None)     # a few Hz per channel
    result = client.get("/api/acq/channel_check", params={"min_median": 1000}).json()
    assert [v["status"] for v in result["vmms"]] == ["few hits", "few hits"]
    assert all(v["channels"] == [] for v in result["vmms"])


def test_vmm_without_hits(client, chips, config):
    def change():
        chips.detector.chips[1].dead[:] = True
    run(client, chips, uniform_noise(chips, config), change)
    vmm0, vmm1 = client.get("/api/acq/channel_check").json()["vmms"]
    assert vmm0["status"] == "ok" and vmm1["status"] == "no hits"


def test_needs_a_configuration(client):
    assert client.get("/api/acq/channel_check").status_code == 409
