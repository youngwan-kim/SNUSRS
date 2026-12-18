import make_sample
import pytest
from fastapi.testclient import TestClient

from vmmreco import geometry as geo
from vmmreco.server import app


@pytest.fixture
def client():
    return TestClient(app, base_url="http://127.0.0.1:8090")


def test_from_capture_to_saved_geometry(client, samples, tmp_path):
    path = str(samples / "strips.pcapng")
    files = client.get("/api/files", params={"folder": str(samples)}).json()
    assert [f["name"] for f in files["files"]] == ["pads.pcapng", "strips.pcapng"]
    opened = client.post("/api/open", json={"path": path}).json()
    assert len(opened["vmms"]) == 8 and opened["hits"] == sum(v["hits"] for v in opened["vmms"])

    wrong = geo.edit(make_sample.TRUE_STRIPS, [{"op": "reverse", "vmms": ["1.1"]}])
    check = client.post("/api/check", json={"path": path, "geometry": wrong, "detector": 0}).json()
    answer = client.post("/api/geometry/edit", json={"geometry": wrong, "operations": check["suggestions"][0]["operations"],
                                                     "vmms": opened["vmms"]}).json()
    assert answer["geometry"]["vmms"] == make_sample.TRUE_STRIPS["vmms"] and answer["checks"] == []

    target = str(tmp_path / "geo.json")
    body = {"path": target, "geometry": answer["geometry"]}
    assert client.post("/api/geometry/save", json=body).status_code == 200
    refused = client.post("/api/geometry/save", json=body)
    assert refused.status_code == 400 and refused.json()["detail"].endswith("exists already")      # main.js relies on it
    assert client.post("/api/geometry/load", json={"path": target}).json()["geometry"]["vmms"] == wrong["vmms"][:1] + \
        answer["geometry"]["vmms"][1:]


def test_errors_are_readable(client, tmp_path):
    for url, body in (("/api/open", {"path": str(tmp_path / "no.pcapng")}), ("/api/geometry/load", {"path": str(tmp_path)}),
                      ("/api/geometry/edit", {"geometry": {"vmms": 3}}),
                      ("/api/check", {"path": "x", "geometry": geo.empty(), "detector": 0})):
        answer = client.post(url, json=body)
        assert answer.status_code == 400 and isinstance(answer.json()["detail"], str)


def test_only_this_server(client):
    assert client.get("/api/files", headers={"host": "evil.example:8090"}).status_code == 403
    assert client.post("/api/open", json={"path": "x"}, headers={"origin": "http://evil.example"}).status_code == 403
    assert client.get("/", headers={"origin": "http://127.0.0.1:8090"}).status_code == 200


def test_page_files(client):
    import re
    page = client.get("/").text
    for url in re.findall(r'(?:src|href)="(/[^"]+)"', page):
        assert client.get(url).status_code == 200, url


def test_port_in_use(capsys):
    import socket
    from vmmreco.cli import main
    from vmmreco.server import _listen
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]
        assert main(["gui", "--no-browser", "--port", str(port)]) == 1
        assert "is in use" in "".join(capsys.readouterr())
        with _listen(port, any_port=True) as free:
            assert free.getsockname()[1] != port
