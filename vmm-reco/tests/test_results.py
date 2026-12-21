"""Plots of ROOT files: against the histograms that vmm-sdat puts in the file itself."""
import make_sample
import numpy as np
import pytest
import uproot

from vmmreco import results
from vmmreco.cli import main
from vmmreco.convert import Job, find_program

needs_program = pytest.mark.skipif(find_program() is None, reason="convertFile not found")


@pytest.fixture(scope="module")
def converted(samples, tmp_path_factory):
    folder = tmp_path_factory.mktemp("reco")
    jobs = {kind: Job(samples / f"{kind}.pcapng", {"geometry": geometry, "parameters": {}}, folder)
            for kind, geometry in (("strips", make_sample.TRUE_STRIPS), ("pads", make_sample.TRUE_PADS))}
    for job in jobs.values():
        job.run()
        assert job.state == "done", job.message
    return {kind: job.root for kind, job in jobs.items()}


def by_name(found):
    return {p["name"]: p for p in found["plots"]}


@needs_program
@pytest.mark.parametrize("kind", ["strips", "pads"])
def test_same_map_as_vmm_sdat(converted, kind):
    r = results.open_result(converted[kind])
    for position, name in (("", "0_cluster"), ("_utpc", "0_cluster_utpc"), ("_charge2", "0_cluster_charge2")):
        found = by_name(results.plots([r], 0, position))["map"]
        x, y = r.of(0, "clusters_detector", f"pos0{position}", f"pos1{position}")
        ours = np.array(found["counts"][0]).T
        assert ours.sum() == len(x) > 10000 and found["outside"] == [0]
        with uproot.open(r.path) as f:
            if name not in f:
                assert kind == "pads" and position
                continue
            theirs = f[name].values()
            # bins of vmm-sdat are from strip to strip, ours are around the strip: the same clusters, binned as they do
            edges = [f[name].axis(i).edges() for i in (0, 1)]
            copies = 2 if kind == "pads" else 1         # vmm-sdat has every pad cluster twice
            assert (np.histogram2d(x, y, edges)[0] * copies == theirs).all()


@needs_program
def test_strips_are_as_simulated(converted):
    """20,000 particles of equal charge in x and y at the same time."""
    r = results.open_result(converted["strips"].parent)             # the folder is enough
    found = results.plots([r], 0)
    plots, info = by_name(found), found["files"][0]
    assert not found["pads"] and info["hits"] == sum(plots["hits0"]["counts"][0]) + sum(plots["hits1"]["counts"][0])
    assert 19000 < info["clusters"] <= 20000 and all(p["matched"] > 0.97 for p in info["matched"])
    assert abs(plots["sharing"]["mean"][0] - 0.5) < 0.01 and abs(plots["delta"]["mean"][0]) < 1
    assert 3 < plots["size0"]["mean"][0] < 5 and abs(plots["map"]["x"]["bins"] - 256) <= 1


@needs_program
def test_pads(converted):
    found = results.plots([results.open_result(converted["pads"])], 0)
    assert found["pads"] and not {"sharing", "delta", "charge1", "hits2"} & set(by_name(found))
    assert found["files"][0]["copies"] and 19000 < found["files"][0]["clusters"] <= 20100      # 20,000 particles
    one = results.cluster(results.open_result(converted["pads"]), 0, 5)
    p = one["planes"][0]
    assert len(p["strips"]) == len(p["other"]) == len(p["adcs"])
    assert one["position"] == pytest.approx([np.average(p[k], weights=p["adcs"]) for k in ("strips", "other")])


@needs_program
def test_single_cluster(converted):
    r = results.open_result(converted["strips"])
    one = results.cluster(r, 0, 7)
    for p, position in zip(one["planes"], one["position"]):
        assert position == pytest.approx(np.average(p["strips"], weights=p["adcs"]))
    counts = np.array(by_name(results.plots([r], 0))["map"]["counts"][0])
    y, x = np.unravel_index(counts.argmax(), counts.shape)
    assert counts.max() > 1
    near = results.cluster(r, 0, 0, near=[x, y])
    following = results.cluster(r, 0, near["number"] + 1, near=[x, y])
    assert following["number"] > near["number"]
    for c in (near, following):
        assert max(abs(c["position"][0] - x), abs(c["position"][1] - y)) <= 0.5
    assert results.cluster(r, 0, 10 ** 9)["number"] == one["clusters"] - 1


@needs_program
def test_compare(converted, capsys):
    r = results.open_result(converted["strips"])
    for p in results.plots([r, r], 0)["plots"]:
        assert p["counts"][0] == p["counts"][1]
    with pytest.raises(results.ResultError, match="strips in one file and pads"):
        results.plots([r, results.open_result(converted["pads"])], 0)
    assert main(["results", str(converted["strips"]), str(converted["pads"])]) == 0
    assert "charge sharing" in capsys.readouterr().out


def test_file_of_an_older_version(examples):
    """example.root of vmm-sdat, with other branch names."""
    path = examples.parent / "analysis" / "examples_read_data" / "example.root"
    if not path.exists():
        pytest.skip("no example.root")
    r = results.open_result(path)
    plots = by_name(results.plots([r], 1))
    with uproot.open(path) as f:
        branches = results._branches(f["clusters_detector"])
        det, delta = (branches[n].array(library="np") for n in ("det", "delta_plane"))
    t0, t1 = r.of(1, "clusters_detector", "time0", "time1")
    assert np.allclose(np.abs(t0 - t1), np.abs(delta[det == 1]), atol=1e-3) and "delta" in plots
    assert r.entries["clusters_detector"] == 7290


def test_wrong_files(tmp_path):
    (tmp_path / "a.root").write_text("nothing")
    for path in (tmp_path / "a.root", tmp_path / "b.root"):
        with pytest.raises(results.ResultError):
            results.open_result(path)
    (tmp_path / "empty").mkdir()
    with pytest.raises(results.ResultError, match="no ROOT file"):
        results.open_result(tmp_path / "empty")


@needs_program
def test_energy_gain_and_matching(converted, capsys):
    """make_sample gives every particle about 1500 counts, shared by the strips of both planes."""
    r = results.open_result(converted["strips"])
    found = by_name(results.plots([r], 0))
    energy = found["energy"]
    peak = energy["fit"][0]
    total = np.concatenate([a + b for a, b in [r.of(0, "clusters_detector", "adc0", "adc1")]])
    assert peak and abs(peak["mean"] / np.median(total) - 1) < 0.05 and 0 < peak["resolution"] < 60
    gain = found["gain"]
    assert gain["kind"] == "values" and len(gain["values"][0]) == 8 and gain["spread"][0] < 0.05
    for p in (0, 1):
        assert found[f"matching{p}"]["mean"][0] > 95
    # the fit range and the cells are taken
    low, high = peak["mean"] - 300, peak["mean"] + 300
    again = by_name(results.plots([r], 0, fe55=True, fit_range=(low, high), cells=4))
    assert (again["energy"]["fit"][0]["low"], again["energy"]["fit"][0]["high"]) == (low, high)
    assert again["energy"]["fe55"] and len(again["gain"]["values"][0]) == 4
    # pads: energy and gain, no matching
    pads = by_name(results.plots([results.open_result(converted["pads"])], 0))
    assert pads["energy"]["fit"][0] and "gain" in pads and "matching0" not in pads
    assert main(["results", str(converted["strips"]), "--fe55", "--fit-range", f"{low},{high}", "--cells", "4"]) == 0
    out = capsys.readouterr().out
    assert "energy peak" in out and "escape peak" in out and "gain uniformity" in out and "of 4×4 cells" in out
    with pytest.raises(SystemExit):
        main(["results", str(converted["strips"]), "--fit-range", "9,3"])


@needs_program
def test_fit_options_in_the_interface(converted):
    from fastapi.testclient import TestClient
    from vmmreco.server import app
    client = TestClient(app, base_url="http://127.0.0.1:8090")
    path = str(converted["strips"])
    answer = client.post("/api/results", json={"paths": [path], "fe55": True, "fit_low": 2000, "fit_high": 4000, "cells": 5})
    energy = by_name(answer.json())["energy"]
    assert answer.status_code == 200 and energy["fit"][0]["low"] == 2000 and len(by_name(answer.json())["gain"]["values"][0]) == 5
    refused = client.post("/api/results", json={"paths": [path], "fit_low": 900, "fit_high": 800})
    assert refused.status_code == 400 and "lower and a higher" in refused.json()["detail"]
    assert client.post("/api/results", json={"paths": [path], "cells": 0}).status_code == 422
