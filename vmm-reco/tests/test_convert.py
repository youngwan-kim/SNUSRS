"""Conversion, with a stand-in for convertFile."""
import json
import re
import shlex
import stat
import time

import make_sample
import pytest
from fastapi.testclient import TestClient

from vmmreco import geometry as geo
from vmmreco import project as prj
from vmmreco.cli import main
from vmmreco.convert import Job
from vmmreco.server import app

PROJECT = {"geometry": make_sample.TRUE_STRIPS, "parameters": {}}


@pytest.fixture
def program(tmp_path, monkeypatch):
    """A program that behaves as its file "how" says."""
    path = tmp_path / "convertFile"
    path.write_text(f"""#!/bin/bash
case "$(cat '{tmp_path}/how')" in
  good) echo "converting $2"; echo root > "${{2%.pcapng}}_20260101.root";;
  wrong) echo "Flags: much help"; echo "ERROR: Wrong type of argument!: -x"; echo "For meaning of the flags see above"; exit 255;;
  crash) echo "start"; kill -SEGV $$;;
  nothing) ;;
  empty) echo "Total packets: 0"; echo root > "${{2%.pcapng}}_20260101.root";;
  slow) exec sleep 30;;
esac
""")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("SNUSRS_CONVERT", str(path))
    how = tmp_path / "how"
    how.write_text("good")
    return how


def options(words):
    return dict(zip(words[0::2], words[1::2]))


def test_same_arguments_as_the_examples(examples):
    """The run scripts of vmm-sdat, with their parameters, give the same options."""
    for script, changes in (
            ("normal_geometry", {"ccs": 3, "dt": 100, "spc": 200, "crl": 0.2, "cru": 10}),
            ("geometry_pad", {"spc": 1000, "dp": 100, "mp0": 1, "mp1": 1}),
            ("rpc", {"ccs": 3, "dt": 100, "spc": 200, "crl": 0.2, "cru": 10})):
        text = (examples / f"runConversion_{script}.py").read_text()
        wanted = options(eval(re.search(r"args = (\[.*\])", text)[1])[1:])
        geometry, _ = geo.load(examples / wanted["-geo"])
        values = {"algo": int(wanted["-algo"]),
                  "detectors": {str(d["id"]): dict(changes) for d in geometry["detectors"]}}
        ours = options(prj.arguments({"geometry": geometry, "parameters": values}, "x.pcapng", "geo.json"))
        wanted["-coin"] = "center-of-mass"              # misspelt there; convertFile takes it as this
        if "-mp0" in wanted:
            wanted["-mst"] = wanted.pop("-mp0")         # the same parameter
        for name in set(wanted) - {"-f", "-geo", "-info", "-save"}:
            for a, b in zip(wanted[name].strip("[]").split(","), ours[name].strip("[]").split(",")):
                assert a == b, (script, name)
        if script == "rpc":
            assert ours["-save"] == "[[0,2,1,3,10],[0,2,1,3,10],[0,2,1,3,10]]"     # same detectors


def test_values_follow_the_order_of_the_file():
    """Not that of the detector tabs: convertFile numbers the detectors as it meets them."""
    g = geo.edit(geo.empty(), [{"op": "add_detector", "kind": "strips", "size": [64], "detector": d} for d in (1, 2, 3)]
                 + [{"op": "place", "vmm": "1.0", "detector": 3}, {"op": "place", "vmm": "1.1", "detector": 1}])
    values = {"detectors": {"1": {"dt": 11, "hits": False}, "2": {"dt": 22}, "3": {"dt": 33.5}}}
    words = options(prj.arguments({"geometry": g, "parameters": values}, "a.pcapng", "g.json"))
    assert words["-dt"] == "[33.5,11]" and words["-save"] == "[[3],[3,1],[3,1]]"
    words = list(words)
    assert words.index("-hm") > words.index("-save")


@pytest.mark.parametrize("values", [
    {"bc": "40"}, {"bc": 0}, {"nothing": 1}, {"coin": "x"}, {"t0": "[[1,2]]"}, {"algo": True}, {"cal": 3}, {"n": 1.5},
    {"detectors": {"0": {"cs": float("nan")}}}, {"detectors": {"0": {"crl": 3}}}, {"detectors": {"0": {"x": 3}}}, {"detectors": [1]}])
def test_wrong_parameters(values):
    with pytest.raises(prj.ProjectError):
        prj.parameters(values, make_sample.TRUE_STRIPS)


def test_dangerous_numbers_are_refused():
    g = geo.edit(make_sample.TRUE_STRIPS, [{"op": "set_detector", "detector": 0, "number": 16}])
    with pytest.raises(prj.ProjectError, match="up to 15"):
        prj.arguments({"geometry": g}, "a.pcapng", "g.json")


def test_project_file(tmp_path):
    path = tmp_path / f"p{prj.SUFFIX}"
    project = {"geometry": make_sample.TRUE_PADS, "parameters": {"t0": "[[1, 0, run]]", "detectors": {"0": {"dt": 50}}}}
    prj.save(project, path)
    again, _ = prj.load(path)
    assert again["geometry"] == make_sample.TRUE_PADS and again["parameters"]["detectors"]["0"]["dt"] == 50
    assert again["parameters"]["t0"] == "[[1,0,run]]"
    with pytest.raises(prj.ProjectError, match="exists already"):
        prj.save(project, path)
    path.write_text(path.read_text().replace('"vmmreco": 1', '"vmmreco": 2'))
    with pytest.raises(prj.ProjectError, match="newer"):
        prj.load(path)


def test_folder_of_a_conversion(program, samples, tmp_path):
    calibration = tmp_path / "my calib.json"
    calibration.write_text("{}")
    job = Job(samples / "strips.pcapng", {**PROJECT, "parameters": {"cal": str(calibration)}}, tmp_path / "out")
    job.run()
    assert job.state == "done", job.message
    assert {f.name for f in job.folder.iterdir()} == {
        "strips.pcapng", "strips_20260101.root", "geometry.json", "project.vmmreco.json", "calibration.json",
        "conversion.json", "convertFile.log"}
    record = json.loads((job.folder / "conversion.json").read_text())
    assert record["state"] == "done" and record["root"] == "strips_20260101.root"
    assert options(record["command"][1:])["-cal"] == "calibration.json"
    assert (job.folder / "convertFile.log").read_text().startswith(f"$ {shlex.join(record['command'])}\n")
    assert prj.load(job.folder / "project.vmmreco.json")[0]["geometry"] == make_sample.TRUE_STRIPS
    second = Job(samples / "strips.pcapng", PROJECT, tmp_path / "out")
    second.run()
    assert second.state == "done" and second.folder != job.folder


@pytest.mark.parametrize("how, text", [("wrong", "exit code 255: ERROR: Wrong type of argument!: -x"),
                                       ("crash", "stopped by signal 11"), ("nothing", "no ROOT file"),
                                       ("empty", "any packet")])
def test_failures_are_explained(program, samples, tmp_path, how, text):
    program.write_text(how)
    job = Job(samples / "strips.pcapng", PROJECT, tmp_path / "out")
    job.run()
    assert job.state == "failed" and text in job.message
    assert json.loads((job.folder / "conversion.json").read_text())["state"] == "failed"


def test_missing_files(program, samples, tmp_path, monkeypatch):
    for capture, project, text in ((tmp_path / "no.pcapng", PROJECT, "no file"),
                                   (samples / "strips.pcapng", {**PROJECT, "parameters": {"cal": "/no.json"}}, "Calibration")):
        job = Job(capture, project, tmp_path / "out")
        job.run()
        assert job.state == "failed" and text in job.message
    monkeypatch.setenv("SNUSRS_CONVERT", "/no/program")
    job = Job(samples / "strips.pcapng", PROJECT, tmp_path / "out")
    job.run()
    assert "/no/program not found" in job.message


def test_command_line(program, samples, tmp_path, capsys):
    geometry, capture, out = str(tmp_path / "g.json"), str(samples / "strips.pcapng"), str(tmp_path / "out")
    geo.save(make_sample.TRUE_STRIPS, geometry)
    base = ["convert", capture, "--geo", geometry, "-o", out]
    assert main([*base, "--dry-run", "--set", "0.dt=77", "--set", "bc=40", "--set", "planes=no"]) == 0
    text = capsys.readouterr().out
    assert "-dt 77" in text and "-bc 40" in text and "'[[0],[],[0]]'" in text and not (tmp_path / "out").exists()
    project = str(tmp_path / "p.vmmreco.json")
    assert main([*base, "--set", "cs=3", "--save", project]) == 0 and ".root" in capsys.readouterr().out
    assert main(["convert", capture, "--project", project, "--dry-run"]) == 0 and "-cs 3" in capsys.readouterr().out
    assert main([*base, "--set", "7.dt=1"]) == 1 and main([*base, "--set", "zz=1"]) == 1
    program.write_text("wrong")
    assert main(base) == 1 and "Wrong type of argument" in capsys.readouterr().out


def test_queue_of_the_interface(program, samples, tmp_path):
    with TestClient(app, base_url="http://127.0.0.1:8090") as client:
        def wait(state, number):
            for _ in range(100):
                job = next(j for j in client.get("/api/jobs").json() if j["id"] == number)
                if job["state"] == state:
                    return job
                time.sleep(0.05)
            raise AssertionError(job)
        body = {"captures": [str(samples / "strips.pcapng")] * 2, "geometry": make_sample.TRUE_STRIPS, "parameters": {},
                "output": str(tmp_path / "out")}
        assert "-geo geometry.json" in client.post("/api/convert/command", json=body).json()["command"]
        first, second = client.post("/api/convert", json=body).json()
        assert wait("done", second["id"])["size"] == 5 and wait("done", first["id"])
        assert "converting strips.pcapng" in client.get(f"/api/jobs/{first['id']}/log").json()["log"]
        program.write_text("slow")
        running, waiting = client.post("/api/convert", json=body).json()
        wait("running", running["id"])
        for job in (waiting, running):
            client.post(f"/api/jobs/{job['id']}/cancel")
            assert wait("cancelled", job["id"])
        assert client.post("/api/convert", json={**body, "parameters": {"bc": 0}}).status_code == 400
        third, = client.post("/api/convert", json={**body, "captures": body["captures"][:1]}).json()
        wait("running", third["id"])
        start = time.monotonic()
    assert time.monotonic() - start < 3             # stopping the server stops convertFile
