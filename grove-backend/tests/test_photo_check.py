"""The photo check says so when it could not check. A model failure is reported as "not checked" (never as a pass),
isn't cached, and still lets the person carry on."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

from fakes import Collection, FakeDb  # noqa: E402

PATH = "grove-app/uploads/u1/p.png"


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    db.photo_validations = Collection()
    db.users.docs.append({"id": "u1", "tier": "free"})
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(server, "get_object", lambda path: (b"\x89PNG\r\n\x1a\n" + b"\x00" * 16, "image/png"))
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    yield db, TestClient(server.app)
    server.app.dependency_overrides.pop(server.get_current_user, None)


def model(monkeypatch, answer):
    async def fake(system, prompt, image):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(server, "call_claude_vision", fake)


def test_a_model_failure_is_reported_as_not_checked_and_not_cached(world, monkeypatch):
    db, client = world
    model(monkeypatch, RuntimeError("down"))
    body = client.post("/api/plants/validate-photo", json={"path": PATH}).json()
    assert body["checked"] is False
    assert body["accepted"] is None
    assert body["error"] == "validation_unavailable"
    assert db.photo_validations.docs == []


def test_a_reply_that_cannot_be_read_is_also_reported_as_not_checked(world, monkeypatch):
    db, client = world
    model(monkeypatch, "I like this plant!")
    body = client.post("/api/plants/validate-photo", json={"path": PATH}).json()
    assert body["checked"] is False and body["accepted"] is None
    assert db.photo_validations.docs == []


def test_a_real_result_says_it_was_checked(world, monkeypatch):
    db, client = world
    model(monkeypatch, '{"hasPlant": true, "isMainSubject": true, "isBlurry": false, "isDark": false, "feedback": ""}')
    body = client.post("/api/plants/validate-photo", json={"path": PATH}).json()
    assert body["checked"] is True and body["accepted"] is True
    again = client.post("/api/plants/validate-photo", json={"path": PATH}).json()
    assert again["cached"] is True and again["checked"] is True


def test_a_rejected_photo_still_says_it_was_checked(world, monkeypatch):
    db, client = world
    model(monkeypatch, '{"hasPlant": true, "isMainSubject": true, "isBlurry": true, "isDark": false, "feedback": "A bit blurry."}')
    body = client.post("/api/plants/validate-photo", json={"path": PATH}).json()
    assert body["checked"] is True and body["accepted"] is False and body["feedback"] == "A bit blurry."
