"""Choosing the folder of the configuration files in the interface."""
import json

from fastapi.testclient import TestClient


def test_choose_folder_lists_its_files_and_is_kept(client, config, tmp_path, monkeypatch):
    monkeypatch.delenv("SNUSRS_CONFIG_DIR", raising=False)
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    (folder / "a.json").write_text(json.dumps(config))
    (folder / "sub").mkdir()

    browse = client.get("/api/config/browse", params={"path": str(tmp_path)}).json()
    assert "elsewhere" in browse["folders"] and browse["parent"]
    assert client.get("/api/config/browse", params={"path": str(folder)}).json()["files"] == 1

    r = client.put("/api/config/folder", json={"folder": str(folder)})
    assert r.status_code == 200 and r.json()["folder"] == str(folder.resolve())
    assert client.get("/api/config/list").json() == ["a.json"]
    assert client.post("/api/config/load", json={"filename": "a.json"}).status_code == 200
    assert str(folder.resolve()) in [o["path"] for o in client.get("/api/config/folder").json()["offers"]]

    # kept for the next start
    from config import folder as config_folder
    from core.settings import settings
    settings.config_dir = tmp_path
    config_folder.restore()
    assert settings.config_dir == folder.resolve()


def test_environment_wins_at_the_start(client, tmp_path, monkeypatch):
    folder = tmp_path / "chosen"
    folder.mkdir()
    client.put("/api/config/folder", json={"folder": str(folder)})
    from config import folder as config_folder
    from core.settings import settings
    monkeypatch.setenv("SNUSRS_CONFIG_DIR", str(tmp_path))
    settings.config_dir = tmp_path
    config_folder.restore()
    assert settings.config_dir == tmp_path
    assert client.get("/api/config/folder").json()["fixed"]


def test_bad_folders(client, tmp_path):
    assert client.put("/api/config/folder", json={"folder": str(tmp_path / "missing")}).status_code == 404
    assert client.put("/api/config/folder", json={"folder": "relative/path"}).status_code == 400


def test_only_the_controller_browses(app, client, tmp_path):
    remote = TestClient(app, client=("192.168.1.20", 50000))
    assert remote.get("/api/config/browse", params={"path": str(tmp_path)}).status_code == 403
    assert remote.put("/api/config/folder", json={"folder": str(tmp_path)}).status_code == 403
    assert remote.get("/api/config/folder").status_code == 200        # what is used, for everybody
