"""Parallel requests can't get past the AI caps or the free photo-ID allowance, and a model reply that can't be read
still counts as a call (the model was paid for it). Reservations live in memory like the rate limits do."""
import asyncio
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import entitlements  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402


class SlowCollection(Collection):
    """Every database call gives other requests a turn, as a real database does."""

    async def count_documents(self, flt):
        await asyncio.sleep(0)
        return await super().count_documents(flt)

    async def find_one(self, flt, projection=None):
        await asyncio.sleep(0)
        return await super().find_one(flt, projection)

    async def insert_one(self, doc):
        await asyncio.sleep(0)
        return await super().insert_one(doc)


@pytest.fixture
def slow_world(monkeypatch):
    db = FakeDb()
    db.users = SlowCollection()
    db.ai_usage = SlowCollection()
    db.users.docs.append({"id": "u1", "tier": "free"})
    monkeypatch.setattr(server, "db", db)
    monkeypatch.delenv("FREE_ID_ALLOWANCE", raising=False)
    monkeypatch.delenv("AI_BURST_PER_MINUTE", raising=False)
    entitlements.reset_pending()
    yield db
    entitlements.reset_pending()


async def run_guards(n, **kw):
    async def one():
        try:
            await server._ai_guard({"user_id": "u1"}, **kw)
            return 200
        except HTTPException as e:
            return e.status_code

    return await asyncio.gather(*[one() for _ in range(n)])


def test_ten_parallel_photo_ids_get_only_the_three_free_ones(slow_world):
    codes = asyncio.run(run_guards(10, uses_free_id=True))
    assert codes.count(200) == 3
    assert codes.count(402) == 7


def test_parallel_calls_cannot_go_past_the_burst_cap(slow_world):
    codes = asyncio.run(run_guards(12))
    assert codes.count(200) == entitlements._int_setting("AI_BURST_PER_MINUTE")
    assert codes.count(429) == 12 - codes.count(200)


def test_a_finished_call_gives_its_reservation_back(slow_world):
    asyncio.run(run_guards(1))
    assert entitlements.pending("u1") == 1
    asyncio.run(entitlements.record_call(slow_world, "u1", "ai_schedule"))
    assert entitlements.pending("u1") == 0
    assert len(slow_world.ai_usage.docs) == 1  # counted once, not twice


def test_a_reservation_from_a_call_that_never_finished_expires(slow_world):
    asyncio.run(run_guards(1))
    assert entitlements.pending("u1", now=entitlements.time_now() + entitlements.PENDING_SECONDS + 1) == 0


def test_a_reply_the_app_cannot_read_still_counts_as_a_call(slow_world, monkeypatch):
    async def prose(system, prompt, image):
        return "I can see a lovely plant!"  # not JSON

    async def no_match(*a, **k):
        return None

    monkeypatch.setattr(server, "call_claude_vision", prose)
    monkeypatch.setattr(server, "find_library_species", no_match)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    try:
        monkeypatch.setattr(server, "_resolve_image_b64", lambda *a, **k: _done("AAAA"))
        res = TestClient(server.app).post("/api/plants/identify", json={"image_base64": "AAAA"})
    finally:
        server.app.dependency_overrides.pop(server.get_current_user, None)
    assert res.json().get("error") == "identification_failed"
    assert [d["kind"] for d in slow_world.ai_usage.docs] == ["identify"]


async def _done(value):
    return value
