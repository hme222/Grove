"""A person can take their plant notes with them: their own plants and care history, in plain fields, and nothing else."""
import json
import logging
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import rate_limit  # noqa: E402
from fakes import FakeDb  # noqa: E402


@pytest.fixture
def world(monkeypatch):
    rate_limit.reset()
    db = FakeDb()
    db.users.docs += [
        {"id": "u1", "username": "maya", "display_name": "Maya", "email": "maya@x.com", "created_at": "2026-01-05T00:00:00+00:00",
         "password_hash": "HASH-SHOULD-NEVER-LEAVE", "token_version": 3, "sso_google_sub": "g-1", "verification_phone": "555-0100"},
        {"id": "u2", "username": "sam", "email": "sam@x.com", "token_version": 0},
    ]
    db.plants.docs += [
        {"id": "p1", "user_id": "u1", "common_name": "Monstera", "latin_name": "Monstera deliciosa", "nickname": "Big Leafy",
         "room": "Living room", "notes": "Likes the east window", "created_at": "2026-02-01T00:00:00+00:00", "is_archived": False},
        {"id": "p2", "user_id": "u1", "common_name": "Pothos", "nickname": "", "room": "", "notes": "",
         "created_at": "2026-03-01T00:00:00+00:00", "is_archived": True, "archive_reason": "died"},
        {"id": "p9", "user_id": "u2", "common_name": "Fern", "notes": "someone else's", "created_at": "2026-03-01T00:00:00+00:00"},
    ]
    db.care_logs.docs += [
        {"id": "c1", "plant_id": "p1", "user_id": "u1", "action": "water", "notes": "Soil was dry", "logged_at": "2026-02-10T09:00:00+00:00", "photo_url": "grove-app/uploads/u1/x.png"},
        {"id": "c2", "plant_id": "p1", "user_id": "u1", "action": "mist", "notes": "", "logged_at": "2026-02-03T09:00:00+00:00"},
        {"id": "c9", "plant_id": "p9", "user_id": "u2", "action": "water", "notes": "not mine", "logged_at": "2026-02-10T09:00:00+00:00"},
    ]
    monkeypatch.setattr(server, "db", db)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "maya@x.com"}
    yield db, TestClient(server.app)
    server.app.dependency_overrides.pop(server.get_current_user, None)


def test_the_export_has_the_persons_plants_with_their_care_history_oldest_first(world):
    _, client = world
    body = client.get("/api/users/me/export").json()
    assert body["account"] == {"username": "maya", "display_name": "Maya", "email": "maya@x.com", "joined": "2026-01-05T00:00:00+00:00"}
    names = [p["name"] for p in body["plants"]]
    assert names == ["Big Leafy", "Pothos"]  # the nickname if there is one, in the order they were added
    first = body["plants"][0]
    assert first["species"] == "Monstera" and first["latin_name"] == "Monstera deliciosa"
    assert first["room"] == "Living room" and first["notes"] == "Likes the east window"
    assert [c["action"] for c in first["care"]] == ["mist", "water"]
    assert first["care"][1] == {"action": "water", "date": "2026-02-10T09:00:00+00:00", "notes": "Soil was dry"}


def test_archived_plants_are_included_and_say_so(world):
    _, client = world
    plants = {p["species"]: p for p in client.get("/api/users/me/export").json()["plants"]}
    assert plants["Pothos"]["archived"] is True and plants["Pothos"]["archive_reason"] == "died"
    assert plants["Monstera"]["archived"] is False and "archive_reason" not in plants["Monstera"]


def test_nothing_secret_and_nothing_of_anyone_elses_is_in_it(world):
    _, client = world
    text = client.get("/api/users/me/export").text
    for private in ("HASH-SHOULD-NEVER-LEAVE", "token_version", "g-1", "555-0100", "sam@x.com", "someone else", "not mine", "Fern", "grove-app/uploads"):
        assert private not in text, private


def test_it_can_be_asked_for_only_a_few_times_an_hour(world):
    _, client = world
    codes = [client.get("/api/users/me/export").status_code for _ in range(6)]
    assert codes[:3] == [200, 200, 200] and 429 in codes


def test_each_export_is_logged_without_the_contents(world, caplog):
    _, client = world
    caplog.set_level(logging.INFO, logger="security")
    client.get("/api/users/me/export")
    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == "security"]
    assert any(e.get("event") == "account.exported" and e.get("user_id") == "u1" for e in events)
    assert "Monstera" not in " ".join(r.getMessage() for r in caplog.records)


def test_a_signed_out_request_is_refused(world):
    _, client = world
    server.app.dependency_overrides.pop(server.get_current_user, None)
    assert client.get("/api/users/me/export").status_code == 401
