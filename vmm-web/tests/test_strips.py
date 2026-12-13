"""Hits per detector strip from a map in convertFile's -vmm/-axis syntax."""
import pytest
from pydantic import ValidationError

from acquisition.strips import StripMap
from conftest import activate, wait_until


def test_strip_order_flip_and_swap():
    counts = {"2.0": list(range(64)), "2.1": [100 + c for c in range(64)], "2.2": [7] * 64}
    m = StripMap(vmm="[[0,0,2,0],[0,0,2,1],[0,1,2,2]]", axis="[[[0,0],0],[[0,1],1]]")
    assert m.planes() == [{"detector": 0, "plane": 0, "flip": False, "vmms": ["2.0", "2.1"]},
                          {"detector": 0, "plane": 1, "flip": True, "vmms": ["2.2"]}]
    x, y = m.profiles(counts)
    assert x["hits"] == list(range(64)) + [100 + c for c in range(64)] and y["hits"] == [7] * 64
    flipped = StripMap(vmm="[[0,0,2,0],[0,0,2,1]]", axis="[[[0,0],1]]").profiles(counts)[0]["hits"]
    assert flipped == x["hits"][::-1]
    swapped = StripMap(vmm="[[0,0,2,0]]", swap=True).profiles(counts)[0]["hits"]
    assert swapped[:4] == [1, 0, 3, 2]
    assert StripMap(vmm="[[1,0,5,0]]").profiles(counts)[0]["hits"] == [0] * 64     # no data yet


@pytest.mark.parametrize("vmm, axis, problem", [
    ("[[0,0,2]]", "", "detector, plane, fec, vmm"),
    ("[[0,2,2,0]]", "", "plane 0 or 1"),
    ("[[0,0,2,0],[1,0,2,0]]", "", "appears twice"),
    ("[0,0,2,0", "", "not a list"),
    ("[[0,0,2,0]]", "[[[0,1],0]]", "has no VMM"),
    ("[[0,0,2,0]]", "[[0,0],2]", "flip 0 or 1"),
])
def test_bad_maps(vmm, axis, problem):
    with pytest.raises(ValidationError, match=problem):
        StripMap(vmm=vmm, axis=axis)


def test_strip_profiles_in_the_monitor(client, config, sim, tmp_path, app):
    from fastapi.testclient import TestClient
    assert client.get("/api/acq/status").json()["strips"] == []
    r = client.put("/api/acq/strip_map", json={"vmm": "[[0,0,2,0],[0,1,2,2]]", "axis": "[[[0,1],1]]"})
    assert r.status_code == 200 and len(r.json()["planes"]) == 2
    assert (tmp_path / "data" / "strip_map.json").exists()
    activate(client, config)
    client.post("/api/fec/configure")
    client.post("/api/acq/start")
    wait_until(lambda: client.get("/api/state").json()["stats"]["total_hits"] == 292872)
    client.post("/api/acq/stop")
    snap = client.get("/api/acq/status").json()
    x, y = snap["strips"]
    assert x["hits"] == snap["channels_per_vmm"]["2.0"]
    assert y["hits"] == snap["channels_per_vmm"]["2.2"][::-1]
    assert client.put("/api/acq/strip_map", json={"vmm": "[[0,0,2]]"}).status_code == 422
    with TestClient(app, client=("10.1.2.3", 50000)) as viewer:
        assert viewer.put("/api/acq/strip_map", json={"vmm": ""}).status_code == 403
        assert viewer.get("/api/acq/strip_map").json()["vmm"] == "[[0,0,2,0],[0,1,2,2]]"
