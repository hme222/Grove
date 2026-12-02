"""File links carry a short-lived token that can read files and nothing else, never the sign-in token."""
import os
from datetime import datetime, timedelta, timezone

import jwt
import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PATH = "grove-app/uploads/u1/own.png"


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    db.bouquets = Collection()
    db.users.docs.append({"id": "u1", "email": "a@b.co"})
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(server, "get_object", lambda path: (PNG, "image/png"))
    return TestClient(server.app)


def bearer(user_id="u1"):
    return {"Authorization": f"Bearer {auth.create_access_token(user_id, 'a@b.co')}"}


# ---------- getting a file token ----------

def test_a_signed_in_person_can_get_a_file_token(world):
    res = world.get("/api/auth/file-token", headers=bearer())
    assert res.status_code == 200
    body = res.json()
    assert body["token"] and 0 < body["expires_in"] <= 3600
    assert auth.decode_file_token(body["token"])["user_id"] == "u1"


def test_no_file_token_without_signing_in(world):
    assert world.get("/api/auth/file-token").status_code == 401


def test_a_file_token_cannot_be_used_to_get_a_file_token(world):
    ft = auth.create_file_token("u1")
    assert world.get("/api/auth/file-token", headers={"Authorization": f"Bearer {ft}"}).status_code == 401


# ---------- using it ----------

def test_a_file_loads_with_a_valid_file_token(world):
    res = world.get(f"/api/files/{PATH}", params={"ft": auth.create_file_token("u1")})
    assert res.status_code == 200 and res.headers["content-type"] == "image/png"


def test_a_file_does_not_load_with_a_bad_or_missing_file_token(world):
    assert world.get(f"/api/files/{PATH}", params={"ft": "not-a-token"}).status_code == 401
    assert world.get(f"/api/files/{PATH}").status_code == 401


def test_an_expired_file_token_is_refused(world):
    expired = jwt.encode(
        {"user_id": "u1", "type": "file", "exp": datetime.now(timezone.utc) - timedelta(seconds=5)},
        auth.JWT_SECRET, algorithm=auth.JWT_ALGORITHM,
    )
    assert world.get(f"/api/files/{PATH}", params={"ft": expired}).status_code == 401


def test_a_file_token_for_someone_who_no_longer_exists_is_refused(world):
    assert world.get(f"/api/files/{PATH}", params={"ft": auth.create_file_token("gone")}).status_code == 401


def test_the_sign_in_token_no_longer_works_in_a_link(world):
    token = auth.create_access_token("u1", "a@b.co")
    assert world.get(f"/api/files/{PATH}", params={"auth": token}).status_code == 401
    assert world.get(f"/api/files/{PATH}", params={"ft": token}).status_code == 401  # wrong kind of token


# ---------- what a file token cannot do ----------

def test_a_file_token_is_not_a_sign_in_token(world):
    ft = auth.create_file_token("u1")
    assert world.get("/api/entitlements/me", headers={"Authorization": f"Bearer {ft}"}).status_code == 401
    assert world.get("/api/entitlements/me", params={"auth": ft}).status_code == 401


def test_a_sign_in_token_in_the_query_string_is_ignored_everywhere(world):
    token = auth.create_access_token("u1", "a@b.co")
    assert world.get("/api/entitlements/me", params={"auth": token}).status_code == 401
    assert world.get("/api/entitlements/me", headers=bearer()).status_code == 200


def test_a_file_token_is_not_accepted_as_a_refresh_token(world):
    ft = auth.create_file_token("u1")
    assert world.post("/api/auth/refresh", json={"refresh_token": ft}).status_code == 401
