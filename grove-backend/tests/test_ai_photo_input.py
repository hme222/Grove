"""Photos sent to the model: only your own stored files, and only real images of a sane size."""
import base64
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import storage  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
OWN = "grove-app/uploads/u1/own.png"
THEIRS = "grove-app/uploads/u2/theirs.png"


def b64(data):
    return base64.b64encode(data).decode()


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    db.photo_validations = Collection()
    db.users.docs.append({"id": "u1", "tier": "pro"})
    monkeypatch.setattr(server, "db", db)
    reads, model_calls = [], []

    def fake_get(path):
        reads.append(path)
        return PNG, "image/png"

    async def fake_vision(system, prompt, image):
        model_calls.append(image)
        return "{}"

    monkeypatch.setattr(server, "get_object", fake_get)
    monkeypatch.setattr(server, "call_claude_vision", fake_vision)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    yield reads, model_calls
    server.app.dependency_overrides.pop(server.get_current_user, None)


# ---------- whose file ----------

def test_a_path_is_yours_only_inside_your_own_folder():
    assert storage.owns_path(OWN, "u1")
    assert not storage.owns_path(THEIRS, "u1")
    assert not storage.owns_path("grove-app/uploads/u1/../u2/theirs.png", "u1")
    assert not storage.owns_path("grove-app/uploads/u10/x.png", "u1")  # u1 is not a prefix match for u10
    assert not storage.owns_path("", "u1")


@pytest.mark.parametrize("url", ["/api/plants/identify", "/api/plants/validate-photo"])
def test_another_persons_photo_is_never_read_or_sent_to_the_model(world, url):
    reads, model_calls = world
    res = TestClient(server.app).post(url, json={"path": THEIRS})
    assert res.status_code == 403
    assert reads == [] and model_calls == []


def test_your_own_photo_is_read_for_identification(world):
    reads, _ = world
    res = TestClient(server.app).post("/api/plants/identify", json={"path": OWN})
    assert res.status_code != 403
    assert reads == [OWN]


# ---------- what is sent ----------

def test_a_base64_payload_that_is_not_an_image_is_refused_before_the_model(world):
    _, model_calls = world
    res = TestClient(server.app).post("/api/plants/identify", json={"image_base64": b64(b"<html>not a photo</html>")})
    assert res.status_code == 400
    assert model_calls == []


def test_a_base64_payload_over_the_upload_limit_is_refused_before_the_model(world, monkeypatch):
    _, model_calls = world
    monkeypatch.setattr(server.limits, "MAX_UPLOAD_BYTES", 64)
    res = TestClient(server.app).post("/api/plants/identify", json={"image_base64": b64(PNG + b"\x00" * 200)})
    assert res.status_code == 400
    assert model_calls == []


def test_a_real_base64_image_reaches_the_model(world):
    _, model_calls = world
    TestClient(server.app).post("/api/plants/identify", json={"image_base64": "data:image/png;base64," + b64(PNG)})
    assert model_calls == [b64(PNG)]
