"""Archiving a plant can carry an optional, gently asked reason ("what happened?"). It is kept with the plant so the
goodbye can be kind, and it is cleared if the plant comes back. It is never required."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

from fakes import FakeDb  # noqa: E402


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    db.users.docs.append({"id": "u1", "username": "maya", "token_version": 0})
    db.plants.docs += [{"id": "p1", "user_id": "u1", "common_name": "Monstera", "is_archived": False},
                       {"id": "p2", "user_id": "u2", "common_name": "Pothos", "is_archived": False}]
    monkeypatch.setattr(server, "db", db)

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(server, "_require_plant_room", nothing, raising=False)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    yield db, TestClient(server.app)
    server.app.dependency_overrides.pop(server.get_current_user, None)


def plant(db, pid="p1"):
    return next(p for p in db.plants.docs if p["id"] == pid)


def test_archiving_without_a_reason_works_as_before(world):
    db, client = world
    res = client.delete("/api/plants/p1")
    assert res.status_code == 200
    assert plant(db)["is_archived"] is True
    assert "archive_reason" not in plant(db)


@pytest.mark.parametrize("reason", ["died", "gave_away", "moved", "not_for_me", "other"])
def test_a_reason_is_kept_with_the_plant_and_when(world, reason):
    db, client = world
    assert client.delete(f"/api/plants/p1?reason={reason}").status_code == 200
    assert plant(db)["archive_reason"] == reason
    assert plant(db)["archived_at"]


def test_a_reason_that_is_not_one_of_the_choices_is_refused_and_nothing_is_archived(world):
    db, client = world
    for bad in ("because%20reasons", "x" * 200, "DIED"):
        assert client.delete(f"/api/plants/p1?reason={bad}").status_code == 422
    assert plant(db)["is_archived"] is False


def test_someone_elses_plant_is_still_not_found_with_or_without_a_reason(world):
    db, client = world
    assert client.delete("/api/plants/p2?reason=died").status_code == 404
    assert plant(db, "p2")["is_archived"] is False


def test_restoring_a_plant_forgets_why_it_left(world):
    db, client = world
    client.delete("/api/plants/p1?reason=moved")
    assert client.post("/api/plants/p1/restore").status_code == 200
    assert plant(db)["is_archived"] is False
    assert "archive_reason" not in plant(db) and "archived_at" not in plant(db)
