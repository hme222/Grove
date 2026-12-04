"""A session can be ended from the server: a password reset, signing out everywhere, or changing the email ends every
access token and refresh token issued before it. Before this, only the refresh token noticed."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import auth_flow  # noqa: E402
from fakes import FakeDb  # noqa: E402


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    db.users.docs.append({
        "id": "u1", "email": "maya@x.com", "username": "maya", "password_hash": auth.hash_password("moss-fern-71"),
        "email_confirmed": True, "token_version": 0,
    })
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(auth_flow, "email_verification_enabled", lambda: True)

    async def nothing(*a, **k):
        return "link"

    monkeypatch.setattr(server, "_send_confirmation", nothing)
    return db, TestClient(server.app)


def bearer(tv=None):
    return {"Authorization": "Bearer " + (auth.create_access_token("u1", "maya@x.com") if tv is None else auth.create_access_token("u1", "maya@x.com", tv))}


def test_an_access_token_carries_the_account_version(world):
    payload = auth.decode_access_token(auth.create_access_token("u1", "maya@x.com", 3))
    assert payload["tv"] == 3


def test_a_token_that_matches_the_account_works(world):
    _, client = world
    assert client.get("/api/auth/file-token", headers=bearer(0)).status_code == 200


def test_an_access_token_from_before_the_version_went_up_is_refused(world):
    db, client = world
    old = bearer(0)
    db.users.docs[0]["token_version"] = 1
    res = client.get("/api/auth/file-token", headers=old)
    assert res.status_code == 401
    assert client.get("/api/auth/file-token", headers=bearer(1)).status_code == 200


def test_an_older_token_with_no_version_counts_as_version_zero(world):
    db, client = world
    legacy = {"Authorization": "Bearer " + auth.jwt.encode(
        {"user_id": "u1", "email": "maya@x.com", "type": "access",
         "exp": auth.datetime.now(auth.timezone.utc) + auth.timedelta(minutes=5)},
        auth.JWT_SECRET, algorithm=auth.JWT_ALGORITHM)}
    assert client.get("/api/auth/file-token", headers=legacy).status_code == 200
    db.users.docs[0]["token_version"] = 1
    assert client.get("/api/auth/file-token", headers=legacy).status_code == 401


def test_a_valid_token_for_an_account_that_no_longer_exists_is_refused(world):
    db, client = world
    db.users.docs.clear()
    assert client.get("/api/auth/file-token", headers=bearer(0)).status_code == 401


def test_signing_out_everywhere_ends_the_access_and_refresh_tokens(world):
    db, client = world
    refresh = auth.create_refresh_token("u1", 0)
    old = bearer(0)
    res = client.post("/api/auth/logout-all", headers=old)
    assert res.status_code == 200
    assert client.get("/api/auth/file-token", headers=old).status_code == 401
    assert client.post("/api/auth/refresh", json={"refresh_token": refresh}).status_code == 401


def test_signing_out_everywhere_needs_a_session(world):
    _, client = world
    assert client.post("/api/auth/logout-all").status_code == 401


def test_changing_the_email_ends_other_sessions_and_hands_back_a_fresh_one(world):
    db, client = world
    old_refresh = auth.create_refresh_token("u1", 0)
    old = bearer(0)
    res = client.post("/api/auth/email/change", json={"email": "maya@new.com", "current_password": "moss-fern-71"}, headers=old)
    assert res.status_code == 200
    assert client.get("/api/auth/file-token", headers=old).status_code == 401
    assert client.post("/api/auth/refresh", json={"refresh_token": old_refresh}).status_code == 401
    body = res.json()
    fresh = {"Authorization": "Bearer " + body["access_token"]}
    assert client.get("/api/auth/file-token", headers=fresh).status_code == 200
    assert client.post("/api/auth/refresh", json={"refresh_token": body["refresh_token"]}).status_code == 200
