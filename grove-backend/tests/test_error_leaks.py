"""A failure inside the server is logged, and the person gets a plain message, never the exception text."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

from fakes import Collection, FakeDb  # noqa: E402

SECRET = "mongodb://internal-host:27017/secret-detail"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    for name in ("bouquets", "bouquet_flowers", "files"):
        setattr(db, name, Collection())
    db.users.docs.append({"id": "u1"})
    db.plants.docs.append({"id": "p1", "user_id": "u1", "common_name": "Pothos", "photos": []})
    db.bouquets.docs.append({"id": "b1", "user_id": "u1", "name": "Tulips", "notes": "pink tulips",
                             "photo_url": "grove-app/uploads/u1/b.png"})
    db.bouquet_flowers.docs.append({"id": "f1", "bouquet_id": "b1", "common_name": "Tulip", "vase_life_days": 5})
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(server, "get_object", lambda path: (PNG, "image/png"))

    def boom(*a, **k):
        raise RuntimeError(SECRET)

    async def aboom(*a, **k):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(server, "put_object", boom)
    for fn in ("suggest_watering_schedule", "generate_plant_biography", "call_claude", "call_claude_vision"):
        monkeypatch.setattr(server, fn, aboom)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    yield TestClient(server.app, raise_server_exceptions=False)
    server.app.dependency_overrides.pop(server.get_current_user, None)


def assert_plain_failure(res):
    assert res.status_code == 500
    assert "internal-host" not in res.text and "secret-detail" not in res.text and "RuntimeError" not in res.text


@pytest.mark.parametrize("method,url", [
    ("post", "/api/plants/p1/ai-schedule"),
    ("post", "/api/plants/p1/generate-biography"),
    ("post", "/api/bouquets/b1/identify"),
    ("post", "/api/bouquets/b1/identify-text"),
    ("get", "/api/bouquets/b1/care-plan"),
])
def test_a_failed_model_call_does_not_show_the_exception(world, method, url):
    assert_plain_failure(getattr(world, method)(url))


@pytest.mark.parametrize("url", ["/api/upload", "/api/plants/p1/photo", "/api/plants/p1/photos", "/api/bouquets/b1/photo"])
def test_a_failed_save_does_not_show_the_exception(world, url):
    assert_plain_failure(world.post(url, files={"file": ("a.png", PNG, "image/png")}))


def test_a_batch_failure_does_not_show_the_exception(world, monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(server.db.plants, "insert_one", boom)
    res = world.post("/api/plants/batch", json={"plants": [{"common_name": "Pothos", "photo_url": "grove-app/uploads/u1/a.png"}]})
    assert res.status_code == 200
    body = res.json()
    assert body["created"] == 0 and body["failed"] == 1
    assert "internal-host" not in res.text and "secret-detail" not in res.text
