"""Runs of vmm-web, old captures with packet size limit 0, and vmm-web's strip map."""
import json
import struct
import sys

import make_sample
import numpy as np
import pytest
from fastapi.testclient import TestClient

from conftest import REPO
from vmmreco import geometry as geo
from vmmreco import results as res
from vmmreco import runs
from vmmreco.capture import SNAPLEN, read_capture, repair, zero_snaplen
from vmmreco.cli import main
from vmmreco.convert import ConvertError, find_program, jobs_for

STRIP_MAP = "[[0,0,1,0],[0,0,1,1],[0,1,1,2],[0,1,1,3]]"


def break_snaplen(path):
    """What vmm-web's built-in recorder wrote before the fix: snaplen 0 in the interface block."""
    data = bytearray(path.read_bytes())
    data[28 + 12:28 + 16] = bytes(4)
    path.write_bytes(bytes(data))


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    """A run of vmm-web with three subruns; the second one from the old built-in recorder."""
    folder = tmp_path_factory.mktemp("data") / "source" / "Run_0007"
    for n in range(3):
        sub = folder / f"SubRun_{n:03d}"
        sub.mkdir(parents=True)
        path = sub / f"Run_0007_SubRun_{n:03d}_20261221-1400{n:02d}.pcapng"
        make_sample.write(path, make_sample.TRUE_STRIPS, particles=3000, seed=n + 1)
        if n == 1:
            break_snaplen(path)
    (folder / "run.json").write_text(json.dumps({"run_type": "source", "comment": "test"}))
    (folder / "SubRun_000" / "histograms.npz").write_bytes(b"")
    return folder


# ── packet size limit 0 ──────────────────────────────────────────────────────

def test_zero_snaplen_is_found_and_corrected_in_a_copy(samples, tmp_path):
    broken = tmp_path / "old.pcapng"
    broken.write_bytes((samples / "strips.pcapng").read_bytes())
    break_snaplen(broken)
    before = broken.read_bytes()
    assert zero_snaplen(before[:65536]) == [(40, "<")] and not zero_snaplen((samples / "strips.pcapng").read_bytes())
    capture = read_capture(broken)
    assert capture.zero_snaplen and "packet size limit 0" in capture.notes[0]

    fixed = tmp_path / "fixed.pcapng"
    assert repair(broken, fixed) == 1
    assert broken.read_bytes() == before                    # the original is not changed
    after = fixed.read_bytes()
    assert struct.unpack_from("<I", after, 40)[0] == SNAPLEN and after[:40] + after[44:] == before[:40] + before[44:]
    assert not zero_snaplen(after) and after == (samples / "strips.pcapng").read_bytes()
    assert (read_capture(fixed).channel == capture.channel).all()


def test_zero_snaplen_in_pcap_files(tmp_path):
    for order in "<>":
        header = struct.pack(order + "IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 0, 1)
        assert zero_snaplen(header) == [(16, order)]
        path, fixed = tmp_path / "a.pcap", tmp_path / "b.pcap"
        path.write_bytes(header)
        repair(path, fixed)
        assert struct.unpack_from(order + "I", fixed.read_bytes(), 16)[0] == SNAPLEN


def test_repair_command(samples, tmp_path, capsys):
    broken, fixed = tmp_path / "old.pcapng", tmp_path / "fixed.pcapng"
    broken.write_bytes((samples / "strips.pcapng").read_bytes())
    break_snaplen(broken)
    assert main(["repair", str(broken), str(fixed)]) == 0 and not zero_snaplen(fixed.read_bytes())
    assert main(["repair", str(broken), str(fixed)]) == 1          # exists already
    assert main(["repair", str(fixed), str(tmp_path / "x.pcapng")]) == 0
    assert "nothing to correct" in capsys.readouterr().out


# ── runs ─────────────────────────────────────────────────────────────────────

def test_run_folders(run, tmp_path):
    found = runs.subruns(run)
    assert [f.parent.name for f in found] == ["SubRun_000", "SubRun_001", "SubRun_002"]
    assert runs.is_run(run) and not runs.is_run(run / "SubRun_000") and not runs.is_run(found[0])
    assert runs.first_capture(run) == found[0] and runs.first_capture(found[1]) == found[1]
    assert runs.describe(run) == {"name": "Run_0007", "subruns": 3, "type": "source", "comment": "test"}
    assert not runs.subruns(tmp_path)


def test_jobs_of_a_run(run, tmp_path):
    project = {"geometry": make_sample.TRUE_STRIPS, "parameters": {}}
    jobs = jobs_for([run, run / "SubRun_000" / runs.subruns(run)[0].name], project, tmp_path / "out")
    assert len(jobs) == 4 and jobs[3].run_folder is None
    group = jobs[0].run_folder
    assert group.parent == tmp_path / "out" and group.name.startswith("Run_0007_") and group.is_dir()
    assert [j.part for j in jobs[:3]] == ["SubRun_000", "SubRun_001", "SubRun_002"] and {j.run_folder for j in jobs[:3]} == {group}
    assert jobs[1].public()["name"] == "Run_0007 / SubRun_001"
    # by default the conversion goes into the folder of the run
    assert jobs_for([run], project)[0].run_folder.parent == run / "reco"
    with pytest.raises(ConvertError, match="neither a capture nor a run"):
        jobs_for([tmp_path], project)


def test_server_lists_and_opens_runs(run, monkeypatch, tmp_path):
    from vmmreco.server import app
    client = TestClient(app, base_url="http://127.0.0.1:8090")
    listed = client.get("/api/files", params={"folder": str(run.parent)}).json()
    assert listed["runs"] == [runs.describe(run)] and listed["folders"] == []
    inside = client.get("/api/files", params={"folder": str(run)}).json()
    assert inside["runs"] == [] and {"SubRun_000", "SubRun_001", "SubRun_002"} <= set(inside["folders"])
    opened = client.post("/api/open", json={"path": str(run)}).json()
    assert opened["run"]["subruns"] == 3 and opened["path"] == str(run) and "3 subruns" in opened["notes"][0]
    assert opened["vmms"] == read_capture(runs.subruns(run)[0]).vmms()
    second = client.post("/api/open", json={"path": str(runs.subruns(run)[1])}).json()
    assert second["zero_snaplen"] and second["run"] is None

    monkeypatch.setenv("SNUSRS_DATA_DIR", str(tmp_path))
    assert "no strip map" in client.get("/api/strip-map").json()["detail"]
    (tmp_path / "strip_map.json").write_text(json.dumps({"vmm": STRIP_MAP, "axis": "", "swap": False}))
    answer = client.get("/api/strip-map").json()
    assert answer["geometry"] == geo.from_strip_map(STRIP_MAP) and answer["saved"]["vmm"] == STRIP_MAP


# ── vmm-web's strip map ──────────────────────────────────────────────────────

@pytest.mark.parametrize("vmm, axis, swap", [
    (STRIP_MAP, "", False),
    (STRIP_MAP, "[[[0,1],1]]", True),
    ("[[0,0,2,3],[0,0,2,1],[0,1,2,0],[3,0,1,5],[3,1,1,6],[3,1,1,7]]", "[[[3,1],1],[[0,0],1]]", False),
])
def test_strip_map_gives_the_strips_of_vmm_web(vmm, axis, swap, monkeypatch):
    """Hits per strip from the geometry equal those of vmm-web's Live monitor for the same map."""
    monkeypatch.syspath_prepend(str(REPO / "vmm-web" / "backend"))
    from acquisition.strips import StripMap
    live = StripMap(vmm=vmm, axis=axis, swap=swap)
    rng = np.random.default_rng(4)
    channels = {f"{fec}.{number}": rng.integers(0, 1000, 64).tolist() for _, _, fec, number in json.loads(vmm)}
    geometry = geo.from_strip_map(vmm, axis, swap)
    assert not [c for c in geo.checks(geometry) if c["level"] != "info"]
    ours = {}
    for e in geometry["vmms"]:
        for ch in range(64):
            ours.setdefault((e["detector"][ch], e["plane"][ch]), {})[e["id0"][ch]] = channels[geo.key(e)][ch]
    for plane in live.profiles(channels):
        here = ours[plane["detector"], plane["plane"]]
        assert [here[s] for s in range(len(plane["hits"]))] == plane["hits"]
        d = geo.find_detector(geometry, plane["detector"])
        assert d["size"][plane["plane"]] == len(plane["hits"])


def test_strip_map_mistakes():
    for vmm, axis, text in [("", "", "no VMMs"), ("[[0,2,1,0]]", "", "plane is 0 or 1"), ("[1,2]", "", "-vmm"),
                            ("x", "", "not a list"), (STRIP_MAP, "[[0,1]]", "-axis")]:
        with pytest.raises(geo.GeometryError, match=text):
            geo.from_strip_map(vmm, axis)
    with pytest.raises(geo.GeometryError, match="twice|appears|exists"):
        geo.from_strip_map("[[0,0,1,0],[0,1,1,0]]")


def test_geometry_new_from_strip_map(tmp_path, monkeypatch):
    out = tmp_path / "geo.json"
    assert main(["geometry", "new", "--vmm", STRIP_MAP, "--swap", "-o", str(out)]) == 0
    assert geo.load(out)[0] == geo.from_strip_map(STRIP_MAP, "", True)
    monkeypatch.setenv("SNUSRS_DATA_DIR", str(tmp_path))
    (tmp_path / "strip_map.json").write_text(json.dumps({"vmm": STRIP_MAP, "axis": "[[[0,0],1]]", "swap": False}))
    assert main(["geometry", "new", "--from-vmm-web", "-o", str(tmp_path / "web.json")]) == 0
    assert geo.load(tmp_path / "web.json")[0] == geo.from_strip_map(STRIP_MAP, "[[[0,0],1]]")


# ── converting a whole run (needs convertFile) ───────────────────────────────

@pytest.mark.skipif(find_program() is None, reason="convertFile not found")
def test_convert_and_combine_a_run(run, tmp_path, capsys):
    out = tmp_path / "out"
    geometry = tmp_path / "geo.json"
    geometry.write_text(geo.sdat_text(make_sample.TRUE_STRIPS))
    assert main(["convert", str(run), "--geo", str(geometry), "--set", "bc=44.444", "-o", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "Run_0007 / SubRun_001" in printed and "corrected copy" in printed and printed.count("all subruns together") == 1
    group = next(out.iterdir())
    parts = runs.result_parts(group)
    assert [p.name for p in parts] == ["SubRun_000", "SubRun_001", "SubRun_002"]
    # the corrected copy is gone after the conversion: a link to the capture is left
    link = next((group / "SubRun_001").glob("*.pcapng"))
    assert link.is_symlink() and link.resolve() == runs.subruns(run)[1].resolve()
    assert json.loads((group / "SubRun_001" / "conversion.json").read_text())["corrected_copy"]

    single = [res.open_result(p) for p in parts]
    whole = res.open_result(group)
    assert [p.path for p in whole.parts] == [s.path for s in single] and whole.path == group
    counts = [len(s.rows(0)) for s in single]
    assert min(counts) > 1000 and len(whole.rows(0)) == sum(counts)
    assert whole.entries["hits"] == sum(s.entries["hits"] for s in single)
    plots = res.plots([whole], 0)
    assert plots["files"][0]["clusters"] == sum(counts)
    # a cluster of the third subrun, found through the whole run
    number = counts[0] + counts[1] + 5
    assert res.cluster(whole, 0, number) == {**res.cluster(single[2], 0, 5), "number": number, "clusters": sum(counts)}
    # results on the command line and in the interface
    assert main(["results", str(group)]) == 0 and "whole run: SubRun_000, SubRun_001, SubRun_002" in capsys.readouterr().out
    from vmmreco.server import app
    client = TestClient(app, base_url="http://127.0.0.1:8090")
    listed = client.get("/api/files", params={"folder": str(out), "kind": "root"}).json()
    assert listed["runs"] == [{"name": group.name, "subruns": 3}]
    answer = client.post("/api/results", json={"paths": [str(group)]}).json()
    assert answer["parts"] == [[str(p) for p in parts]] and answer["files"][0]["clusters"] == sum(counts)
    assert client.post("/api/results/cluster", json={"path": str(group), "detector": 0, "number": number}).json()["number"] == number


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
