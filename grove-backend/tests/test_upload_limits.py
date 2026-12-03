"""One account can't flood the service with uploads, and a request can't be bigger than the largest thing a screen
sends, whatever the field limits say after the whole body is already in memory."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import rate_limit  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    db.files = Collection()
    db.users.docs.append({"id": "u1", "tier": "free"})
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(server, "put_object", lambda path, data, ct: {"path": path, "size": len(data)})
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    yield db, TestClient(server.app)
    server.app.dependency_overrides.pop(server.get_current_user, None)


def upload(client):
    return client.post("/api/upload", files={"file": ("a.png", PNG, "image/png")})


def test_uploads_are_limited_per_account_and_the_refusal_says_to_wait(world):
    _, client = world
    allowed = rate_limit.UPLOAD_USER[0]
    assert all(upload(client).status_code == 200 for _ in range(allowed))
    res = upload(client)
    assert res.status_code == 429
    assert res.headers.get("retry-after")


def test_one_account_cannot_keep_more_than_the_stored_file_limit(world, monkeypatch):
    db, client = world
    monkeypatch.setattr(server, "MAX_STORED_FILES_PER_USER", 3)
    for i in range(3):
        db.files.docs.append({"id": f"f{i}", "user_id": "u1", "is_deleted": False})
    res = upload(client)
    assert res.status_code == 403
    assert "storage" in res.json()["detail"].lower()


def test_deleted_files_do_not_count_toward_the_stored_file_limit(world, monkeypatch):
    db, client = world
    monkeypatch.setattr(server, "MAX_STORED_FILES_PER_USER", 3)
    for i in range(3):
        db.files.docs.append({"id": f"f{i}", "user_id": "u1", "is_deleted": True})
    assert upload(client).status_code == 200


def test_a_big_json_body_is_refused_before_it_is_read(world):
    _, client = world
    res = client.post("/api/auth/login", content=b'{"email":"' + b"a" * (3 * 1024 * 1024) + b'"}', headers={"content-type": "application/json"})
    assert res.status_code == 413


def test_a_photo_route_takes_a_photo_sized_body_but_not_far_more(world):
    _, client = world
    ok = client.post("/api/upload", files={"file": ("a.png", PNG + b"\x00" * (3 * 1024 * 1024), "image/png")})
    assert ok.status_code == 200
    big = client.post("/api/upload", files={"file": ("a.png", PNG + b"\x00" * (15 * 1024 * 1024), "image/png")})
    assert big.status_code == 413


def test_an_ordinary_small_request_is_untouched(world):
    _, client = world
    assert client.post("/api/auth/login", json={"email": "a@b.co", "password": "x"}).status_code in (401, 429)
