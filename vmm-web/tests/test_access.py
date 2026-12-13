import pytest
from conftest import activate
from core import auth
from fastapi.testclient import TestClient


@pytest.fixture
def remote(app, client):        # client first: it starts the application
    return TestClient(app, client=("192.168.1.20", 50000))


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    async def no_wait(_):
        pass
    monkeypatch.setattr(auth.asyncio, "sleep", no_wait)


def take(c, **kw):
    r = c.post("/api/control/take", json=kw)
    if r.status_code == 200:
        c.headers["X-Control-Token"] = r.json()["token"]
    return r.status_code


def test_every_command_needs_control(app, remote):
    """Also catches new routes that forget the check."""
    free = {"/api/control/take"}
    tested = 0
    for path, methods in app.openapi()["paths"].items():
        for method in set(methods) - {"get"}:
            if path in free:
                continue
            r = remote.request(method, path.replace("{name}", "x"), json={})
            assert r.status_code == 403, f"{method} {path} answered {r.status_code}"
            tested += 1
    assert tested > 15


def test_viewers_can_watch(remote):
    for path in ("/", "/api/state", "/api/log", "/api/run/list", "/api/acq/status"):
        assert remote.get(path).status_code == 200


def test_remote_control(client, remote, config):
    client.post("/api/control/release")
    assert take(remote, name="Kim") == 403                          # no password set
    auth.set_password("correct horse")
    assert auth.settings.password_file.stat().st_mode & 0o777 == 0o600
    assert "correct" not in auth.settings.password_file.read_text()
    assert take(remote, name="Kim", password="wrong") == 403
    assert take(remote, name="Kim", password="correct horse") == 200
    assert activate(remote, config).status_code == 200
    assert client.get("/api/state").json()["control"]["holder"] == "Kim"
    assert remote.post("/api/control/shutdown").status_code == 403  # only on the DAQ PC
    assert activate(client, config).status_code == 403              # one at a time

    assert take(client, name="Shift") == 200                        # the DAQ PC can take over
    assert activate(remote, config).status_code == 403
    assert take(remote, name="Kim", password="correct horse") == 403


def test_control_expires(client, remote, monkeypatch):
    auth.set_password("correct horse")
    now = auth.time.monotonic()
    monkeypatch.setattr(auth.time, "monotonic", lambda: now + auth.TIMEOUT_S + 1)
    assert client.get("/api/state").json()["control"]["holder"] is None
    assert take(remote, name="Kim", password="correct horse") == 200


@pytest.mark.parametrize("host, local", [("127.0.0.1", True), ("::1", True), ("::ffff:127.0.0.1", True),
                                         ("192.168.1.2", False), ("", False), (None, False)])
def test_is_local(host, local):
    assert auth.is_local(host) is local
