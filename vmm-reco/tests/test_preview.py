import make_sample
import numpy as np
import pytest

from vmmreco import geometry as geo
from vmmreco import preview
from vmmreco.capture import read_capture


@pytest.fixture(scope="module")
def strips(samples):
    return read_capture(samples / "strips.pcapng")


def repaired(capture, truth, *operations, detector=0):
    """Damage the true mapping, then apply what the check suggests. Returns (suggested, result)."""
    wrong = geo.edit(truth, list(operations))
    suggested = preview.check_mapping(capture, wrong, detector)["suggestions"]
    return suggested, geo.edit(wrong, [o for s in suggested for o in s["operations"]])


def ids(g):
    return {geo.key(e): (e["id0"], e["id1"]) for e in g["vmms"]}


def test_hit_maps(strips):
    maps = preview.hit_maps(strips, make_sample.TRUE_STRIPS)
    assert [m["plane"] for m in maps] == [0, 1] and sum(map(lambda m: sum(m["hits"]), maps)) == strips.n_hits
    expected = np.zeros(256, int)
    for _, vmm, ch, _ in make_sample.hits(make_sample.TRUE_STRIPS):
        if vmm < 4:
            expected[64 * vmm + ch] += 1
    assert maps[0]["hits"] == expected.tolist()


def test_true_mapping_needs_nothing(strips, samples):
    result = preview.check_mapping(strips, make_sample.TRUE_STRIPS, 0)
    assert result["suggestions"] == [] and all(p["neighbours"] > 0.7 for p in result["planes"])
    assert result["xy"]["events"] > 15000
    pads = read_capture(samples / "pads.pcapng")
    assert preview.check_mapping(pads, make_sample.TRUE_PADS, 0)["suggestions"] == []


@pytest.mark.parametrize("operations", [
    [{"op": "reverse", "vmms": ["1.1"]}],
    [{"op": "reverse", "vmms": ["1.0"]}, {"op": "reverse", "vmms": ["1.3"]}],
    [{"op": "swap_odd_even", "vmms": ["1.2", "1.6"]}],
    [{"op": "exchange", "a": "1.1", "b": "1.2"}],
    [{"op": "exchange", "a": "1.4", "b": "1.5"}, {"op": "reverse", "vmms": ["1.6"]}, {"op": "swap_odd_even", "vmms": ["1.5"]}]])
def test_mistakes_are_found(strips, operations):
    suggested, result = repaired(strips, make_sample.TRUE_STRIPS, *operations)
    assert suggested and ids(result) == ids(make_sample.TRUE_STRIPS)


def test_swapped_pads(samples):
    pads = read_capture(samples / "pads.pcapng")
    _, result = repaired(pads, make_sample.TRUE_PADS, {"op": "swap_odd_even", "vmms": ["1.2"]})
    assert ids(result) == ids(make_sample.TRUE_PADS)


def test_real_data(examples):
    """Example of vmm-sdat with the mapping it comes with: nothing to suggest; with mistakes, they are found."""
    capture = read_capture(examples / "example.pcapng")
    truth, _ = geo.load(examples / "example_normal_geometry.json")
    assert repaired(capture, truth, detector=1)[0] == []
    _, result = repaired(capture, truth, {"op": "reverse", "vmms": ["2.1"]}, {"op": "swap_odd_even", "vmms": ["1.0"]}, detector=1)
    assert ids(result) == ids(truth)
    for name in ("example_rpc", "example_xyu"):
        geometry, _ = geo.load(examples / ("example_rpc.json" if name == "example_rpc" else "example_geometry_xyu.json"))
        capture = read_capture(examples / f"{name}.pcapng")
        for d in geometry["detectors"]:
            assert preview.check_mapping(capture, geometry, d["id"])["suggestions"] == []


def test_empty_detector(strips):
    g = geo.edit(geo.empty(), [{"op": "add_detector", "kind": "strips", "size": [128, 128]}])
    result = preview.check_mapping(strips, g, 0)
    assert result["xy"] is None and result["planes"][0]["pairs"] == 0
    with pytest.raises(geo.GeometryError):
        preview.check_mapping(strips, g, 0, window_ns=float("nan"))
