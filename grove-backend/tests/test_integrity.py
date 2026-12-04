"""One-use links stay one-use under parallel requests, a badge that can't be awarded never turns a saved action into an
error, the waitlist token is kept only as a hash, and the database refuses duplicates the app already tries to prevent."""
import asyncio
import logging
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import auth_flow  # noqa: E402
import seed  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402


class SlowCollection(Collection):
    async def find_one(self, flt, projection=None, sort=None):
        await asyncio.sleep(0)
        return await super().find_one(flt, projection, sort)


def reset_world(monkeypatch):
    db = FakeDb()
    db.password_reset_tokens = SlowCollection()
    db.email_tokens = SlowCollection()
    db.users.docs.append({"id": "u1", "email": "a@b.co", "token_version": 0, "password_hash": "old"})
    future = "2999-01-01T00:00:00+00:00"
    db.password_reset_tokens.docs.append({"token_hash": auth_flow.hash_token("RAW"), "user_id": "u1", "used_at": None, "expires_at": future})
    db.email_tokens.docs.append({"token_hash": auth_flow.hash_token("RAW"), "user_id": "u1", "email": "a@b.co", "used_at": None, "expires_at": future})
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(auth_flow, "email_verification_enabled", lambda: True)
    return db


def outcomes(coros):
    async def one(c):
        try:
            await c
            return 200
        except HTTPException as e:
            return e.status_code

    async def run():
        return await asyncio.gather(*[one(c) for c in coros])

    return asyncio.run(run())


def test_a_reset_link_used_twice_at_once_works_only_once(monkeypatch):
    db = reset_world(monkeypatch)
    body = server.ResetPasswordBody(token="RAW", password="brand-new-1")
    codes = outcomes([server.reset_password(body), server.reset_password(body)])
    assert sorted(codes) == [200, 400]
    assert db.users.docs[0]["token_version"] == 1  # one reset, one session ending


def test_a_confirmation_link_used_twice_at_once_works_only_once(monkeypatch):
    reset_world(monkeypatch)
    body = server.EmailConfirmBody(token="RAW")
    assert sorted(outcomes([server.confirm_email(body), server.confirm_email(body)])) == [200, 400]


def test_a_badge_that_cannot_be_awarded_does_not_fail_the_action(monkeypatch, caplog):
    async def boom(user_id):
        raise RuntimeError("badge catalog unavailable")

    monkeypatch.setattr(server, "_award_badges", boom)
    caplog.set_level(logging.ERROR)
    assert asyncio.run(server.check_and_award_badges("u1")) is None
    assert "badge" in caplog.text.lower()


# ---------- waitlist token ----------

@pytest.fixture
def waitlist(monkeypatch):
    db = FakeDb()
    db.waitlist = Collection()
    monkeypatch.setattr(server, "db", db)
    return db, TestClient(server.app)


def test_the_waitlist_token_is_kept_only_as_a_hash_and_still_works(waitlist):
    db, client = waitlist
    token = client.post("/api/waitlist", json={"email": "w@b.co"}).json()["token"]
    stored = db.waitlist.docs[0]
    assert token and token not in str(stored)
    assert stored["token_hash"] == auth_flow.hash_token(token)
    assert client.patch("/api/waitlist/beta", json={"token": token, "beta": True}).json() == {"beta": True}
    assert db.waitlist.docs[0]["beta"] is True


def test_a_token_stored_the_old_way_still_works(waitlist):
    db, client = waitlist
    db.waitlist.docs.append({"email": "old@b.co", "token": "legacy-token-123456", "beta": False})
    assert client.patch("/api/waitlist/beta", json={"token": "legacy-token-123456", "beta": True}).status_code == 200
    assert db.waitlist.docs[0]["beta"] is True


def test_an_unknown_waitlist_token_is_not_found(waitlist):
    _, client = waitlist
    assert client.patch("/api/waitlist/beta", json={"token": "does-not-exist-123", "beta": True}).status_code == 404


# ---------- indexes ----------

class IndexRecorder:
    def __init__(self, fail=()):
        self.calls, self.fail = [], fail

    async def create_index(self, keys, **kw):
        name = keys if isinstance(keys, str) else tuple(k for k, _ in keys)
        self.calls.append((name, kw))
        if name in self.fail:
            raise RuntimeError("duplicate key found")


class IndexDb:
    def __init__(self, fail=()):
        self._fail = fail
        self.cols = {}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return self.cols.setdefault(name, IndexRecorder(self._fail))


def test_the_integrity_indexes_are_unique_where_the_app_assumes_it(caplog):
    db = IndexDb()
    asyncio.run(seed.ensure_integrity_indexes(db))
    assert (("post_id", "user_id"), {"unique": True}) in db.kudos.calls
    assert (("post_id", "user_id", "type"), {"unique": True}) in db.reactions.calls
    assert (("grove_id", "user_id"), {"unique": True}) in db.grove_members.calls
    assert (("user_id", "plant_id"), {"unique": True}) in db.swap_interests.calls
    assert (("email",), {"unique": True}) in db.waitlist.calls or ("email", {"unique": True}) in db.waitlist.calls


def test_an_index_that_cannot_be_built_is_reported_and_the_rest_still_are(caplog):
    caplog.set_level(logging.WARNING)
    db = IndexDb(fail=(("post_id", "user_id"),))  # existing duplicates would make this one fail
    asyncio.run(seed.ensure_integrity_indexes(db))  # must not raise: startup can't depend on it
    assert "kudos" in caplog.text
    assert db.grove_members.calls and db.swap_interests.calls
