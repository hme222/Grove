"""A password reset ends every session that was open before it."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import auth_flow  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    db.password_reset_tokens = Collection()

    async def update_many(flt, update):
        for d in db.password_reset_tokens.docs:
            if all(d.get(k) == v for k, v in flt.items()):
                d.update(update.get("$set", {}))

    db.password_reset_tokens.update_many = update_many
    db.users.docs.append({"id": "u1", "email": "a@b.co", "password_hash": server.hash_password("oldpass123")})
    monkeypatch.setattr(server, "db", db)
    sent = []
    monkeypatch.setattr(auth_flow, "send_password_reset_email", lambda to, link: sent.append(link) or "sent")
    client = TestClient(server.app)
    client.sent = sent
    return client


def sign_in(client, password):
    res = client.post("/api/auth/login", json={"email": "a@b.co", "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def reset(client, new_password="brandnew123"):
    client.post("/api/auth/password/forgot", json={"email": "a@b.co"})
    token = client.sent[-1].split("token=")[1]
    res = client.post("/api/auth/password/reset", json={"token": token, "password": new_password})
    assert res.status_code == 200, res.text


def refresh(client, token):
    return client.post("/api/auth/refresh", json={"refresh_token": token})


def test_a_session_open_before_a_reset_cannot_refresh_after_it(world):
    old = sign_in(world, "oldpass123")
    assert refresh(world, old["refresh_token"]).status_code == 200
    reset(world)
    assert refresh(world, old["refresh_token"]).status_code == 401


def test_signing_in_after_a_reset_gives_a_session_that_works_and_keeps_working(world):
    reset(world)
    fresh = sign_in(world, "brandnew123")
    again = refresh(world, fresh["refresh_token"])
    assert again.status_code == 200
    assert refresh(world, again.json()["refresh_token"]).status_code == 200  # the rotated token carries the same version


def test_a_second_reset_ends_the_session_from_between_the_two(world):
    reset(world, "brandnew123")
    middle = sign_in(world, "brandnew123")
    server.db.users.docs[0]["password_reset_sent_at"] = None  # a repeat request within a minute is skipped on purpose
    reset(world, "thirdpass123")
    assert refresh(world, middle["refresh_token"]).status_code == 401


def test_a_token_from_before_this_change_still_works_until_a_reset(world):
    # Sessions created before token versions existed carry no version; they count as version 0.
    import auth
    legacy = auth.create_refresh_token("u1")
    assert refresh(world, legacy).status_code == 200
    reset(world)
    assert refresh(world, legacy).status_code == 401


def test_the_token_version_is_raised_in_one_step_not_read_then_written(world, monkeypatch):
    seen = []
    users = server.db.users
    original = users.update_one

    async def spy(flt, update):
        seen.append(update)
        return await original(flt, update)

    monkeypatch.setattr(users, "update_one", spy)
    reset(world)
    changed = [u for u in seen if "password_hash" in u.get("$set", {})]
    assert changed and changed[0].get("$inc") == {"token_version": 1}
    assert "token_version" not in changed[0]["$set"]
