import json

import make_sample
import pytest

from vmmreco import geometry as geo
from vmmreco.cli import main


def strips(*names, size=(128,)):
    return geo.edit(geo.empty(), [{"op": "add_detector", "kind": "strips", "size": list(size), "detector": 0}]
                    + [{"op": "place", "vmm": n, "detector": 0, "start": 64 * i} for i, n in enumerate(names)])


def channel_map(g):
    return {(e["fec"], e["vmm"], ch): (e["detector"][ch], e["plane"][ch], e["id0"][ch], e["id1"] and e["id1"][ch])
            for e in g["vmms"] for ch in range(64)}


def texts(g, data=None, level=None):
    return " / ".join(c["text"] for c in geo.checks(g, data) if level in (None, c["level"]))


def test_examples_survive_saving(examples, tmp_path):
    files = [f for f in examples.glob("example*.json") if "calib" not in f.name]
    assert len(files) >= 9
    for path in files:
        g, _ = geo.load(path)
        again, notes = geo.load(geo.save(g, tmp_path / path.name))
        assert channel_map(g) == channel_map(again) and notes == [], path.name
        assert [d["id"] for d in g["detectors"]] == [d["id"] for d in again["detectors"]]


def test_same_content_as_the_vmm_sdat_file(examples):
    for name in ("example_normal_geometry", "example_geometry_pad", "example_flexible_geometry"):
        original = json.loads((examples / f"{name}.json").read_text())
        g, _ = geo.load(examples / f"{name}.json")
        (_, entries), = geo.to_sdat(g).items()
        whole = original.get("vmm_geometry")
        if whole:
            assert entries == whole


def test_flexible_only_if_needed(examples):
    g, _ = geo.load(examples / "example_flexible_geometry.json")
    assert list(geo.to_sdat(g)) == ["flexible_geometry" if any(map(geo.is_split, g["vmms"])) else "vmm_geometry"]
    g = strips("2.0", size=(64, 64))
    g["vmms"][0]["plane"][32:] = [1] * 32
    assert list(geo.to_sdat(g)) == ["flexible_geometry"]
    assert "flexible_geometry" in texts(g)


@pytest.mark.parametrize("operation", [
    {"op": "reverse", "vmms": ["1.1"]}, {"op": "swap_odd_even", "vmms": ["1.1", "1.2"]},
    {"op": "reverse", "vmms": ["1.0", "1.1"]}, {"op": "exchange", "a": "1.0", "b": "1.3"},
    {"op": "exchange_planes", "detector": 0}])
@pytest.mark.parametrize("truth", [make_sample.TRUE_STRIPS, make_sample.TRUE_PADS])
def test_twice_is_nothing(truth, operation):
    once = geo.edit(truth, [operation])
    assert channel_map(once) != channel_map(truth)
    assert channel_map(geo.edit(once, [operation])) == channel_map(truth)


@pytest.mark.parametrize("operation", [{"op": "flip", "vmms": ["1.1"], "axis": 0}, {"op": "flip", "vmms": ["1.1"], "axis": 1},
                                       {"op": "transpose", "vmms": ["1.1"]}])
def test_pad_operations(operation):
    once = geo.edit(make_sample.TRUE_PADS, [operation])
    assert channel_map(once) != channel_map(make_sample.TRUE_PADS) and texts(once) == ""
    assert channel_map(geo.edit(once, [operation])) == channel_map(make_sample.TRUE_PADS)


def test_operations_in_detail():
    g = strips("2.0", "2.1")
    e = geo.find_vmm
    assert e(geo.edit(g, [{"op": "reverse", "vmms": ["2.0", "2.1"]}]), "2.0")["id0"] == list(range(127, 63, -1))
    assert e(geo.edit(g, [{"op": "swap_odd_even", "vmms": ["2.1"]}]), "2.1")["id0"][:4] == [65, 64, 67, 66]
    assert e(geo.edit(g, [{"op": "place", "vmm": "2.5", "detector": 0, "start": 10, "reverse": True}]), "2.5")["id0"][0] == 73
    # a place that is not used yet may be taken by the other VMM of an exchange
    assert {geo.key(v) for v in geo.edit(g, [{"op": "exchange", "a": "2.1", "b": "3.0"}])["vmms"]} == {"2.0", "3.0"}
    moved = geo.edit(g, [{"op": "shift", "vmms": ["2.1"], "by": 64}])
    assert moved["detectors"][0]["size"] == [192]           # grows
    assert e(geo.edit(g, [{"op": "set_channels", "vmm": "2.0", "channels": {"5": -1, "6": 5}}]), "2.0")["id0"][4:8] == [4, -1, 5, 7]
    assert g == strips("2.0", "2.1")                        # the original is not touched


def test_reverse_keeps_free_channels(examples):
    g = strips("5.2", size=(16,))
    g = geo.edit(g, [{"op": "set_channels", "vmm": "5.2", "channels": {str(ch): ch // 4 if ch % 4 == 0 else -1 for ch in range(64)}}])
    new = geo.find_vmm(geo.edit(g, [{"op": "reverse", "vmms": ["5.2"]}]), "5.2")["id0"]
    assert new[0] == 15 and new[60] == 0 and new[1] == -1


@pytest.mark.parametrize("operation", [
    {"op": "nothing"}, {"op": "reverse"}, {"op": "reverse", "vmms": ["9.9"]}, {"op": "place", "vmm": "x", "detector": 0},
    {"op": "place", "vmm": "2.0", "detector": 7}, {"op": "shift", "vmms": ["2.0"], "by": -1},
    {"op": "place_pads", "vmm": "2.0", "detector": 0}, {"op": "set_channels", "vmm": "2.0", "channels": {"64": 1}},
    {"op": "add_detector", "kind": "strips", "size": [64], "detector": 0}, {"op": "shift", "vmms": ["2.0"], "by": "a"}])
def test_wrong_operations(operation):
    with pytest.raises(geo.GeometryError):
        geo.edit(strips("2.0"), [operation])


# ── traps of convertFile ─────────────────────────────────────────────────────

def sdat(**change):
    return {"detector": 0, "plane": 0, "fec": 2, "vmm": 0, "id0": list(range(64)), **change}


def test_vmm_twice(examples):
    g, notes = geo.load(examples / "example_rpc_plane1.json")
    assert "more than once" in notes[0] and max(g["vmms"][0]["id0"]) == -1
    assert "no connected channel" in texts(g)


def test_detector_numbers():
    g, _ = geo.from_sdat({"vmm_geometry": [sdat(detector=16)]})
    assert "detectors 0–15" in texts(g, level="error")
    entry = sdat(detector=[-1] * 32 + [3] * 32, plane=[0] * 64)
    entry["pos"] = entry.pop("id0")
    g, notes = geo.from_sdat({"flexible_geometry": [entry]})
    assert "255" in notes[0] and g["vmms"][0]["detector"] == [3] * 64 and g["vmms"][0]["id0"][:33] == [-1] * 32 + [32]


def test_double_gaps_and_pads():
    g = geo.edit(strips("2.0"), [{"op": "set_channels", "vmm": "2.0", "channels": {"1": 0}}])
    assert "read by more than one channel, e.g. plane 0, strip 0 by 2.0 ch 0 and 2.0 ch 1" in texts(g, level="error")
    g = geo.edit(strips("2.0"), [{"op": "shift", "vmms": ["2.0"], "by": 64}])
    assert "stop at strip 63" in texts(g, level="warning")
    g, _ = geo.from_sdat({"vmm_geometry": [sdat(id1=[-1] + [0] * 63)]})
    assert "65535" in texts(g, level="error")
    assert texts(strips("2.0", "2.1")) == ""


def test_compared_with_data(samples):
    from vmmreco.capture import read_capture
    data = read_capture(samples / "strips.pcapng").vmms()
    assert texts(make_sample.TRUE_STRIPS, data) == ""
    g = geo.edit(make_sample.TRUE_STRIPS, [{"op": "remove", "vmms": ["1.2"]}, {"op": "exchange", "a": "1.1", "b": "3.0"},
                                           {"op": "set_channels", "vmm": "1.5", "channels": {"30": -1}}])
    text = texts(g, data)
    assert "VMM 1.1, 1.2 are not used" in text and "VMM 3.0 is mapped but has no hits" in text
    assert "channels that are not connected (30)" in text


def test_wrong_files(tmp_path):
    for content in ("[1, 2]", "{", "{}", '{"vmm_geometry": [{"fec": 1}]}', json.dumps({"vmm_geometry": [sdat(id0=[1])]})):
        (tmp_path / "bad.json").write_text(content)
        with pytest.raises(geo.GeometryError):
            geo.load(tmp_path / "bad.json")
    path = geo.save(strips("2.0"), tmp_path / "new.json")
    with pytest.raises(geo.GeometryError, match="exists already"):
        geo.save(strips("2.0"), path)
    geo.save(strips("2.1"), path, overwrite=True)


# ── command line ─────────────────────────────────────────────────────────────

def test_command_line(samples, tmp_path, capsys):
    capture, new = str(samples / "strips.pcapng"), str(tmp_path / "g.json")
    assert main(["info", capture]) == 0 and "1    7" in capsys.readouterr().out
    assert main(["geometry", "new", "--strips", "256x256", "--x", "1.0,1.1,1.2,1.3", "--y", "1.4,1.5,1.6,1.7", "-o", new]) == 0
    assert channel_map(geo.load(new)[0]) == channel_map(make_sample.TRUE_STRIPS)
    capsys.readouterr()
    assert main(["geometry", "check", new, capture]) == 0 and "No problems" in capsys.readouterr().out
    assert main(["geometry", "new", "--strips", "64", "--x", "1.0", "-o", new]) == 1        # exists
    page = tmp_path / "p.html"
    assert main(["preview", capture, "--geo", new, "-o", str(page)]) == 0
    assert "Suggestion" not in page.read_text() and "Detector 0" in page.read_text()


def test_move():
    g = geo.edit(strips("2.0", "2.1", size=(128, 128)), [{"op": "reverse", "vmms": ["2.1"]}])
    e = geo.find_vmm(geo.edit(g, [{"op": "move", "vmm": "2.1", "detector": 0, "plane": 1, "start": 0}]), "2.1")
    assert e["id0"] == list(range(63, -1, -1)) and e["plane"] == [1] * 64
    pads = geo.find_vmm(geo.edit(make_sample.TRUE_PADS, [{"op": "move", "vmm": "1.0", "detector": 0, "start": 16, "start1": 8}]), "1.0")
    assert (pads["id0"][0], pads["id1"][0], pads["id1"][1]) == (16, 8, 9)
    with pytest.raises(geo.GeometryError):
        geo.edit(g, [{"op": "move", "vmm": "2.1", "detector": 0, "plane": 2}])
