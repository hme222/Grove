"""The free plan's room (15 plants, 2 active bouquets) holds however a plant or bouquet comes back or is created,
and anyone who is Pro by a `pro_until` grant is not held to it, same as a paid tier."""
import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

from fakes import Collection, FakeDb  # noqa: E402

FUTURE = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    db.bouquets = Collection()
    db.bouquet_flowers = Collection()
    monkeypatch.setattr(server, "db", db)

    async def nothing(*a, **k):
        return None

    for name in ("check_and_award_badges", "record_check_in", "find_library_species"):
        if hasattr(server, name):
            monkeypatch.setattr(server, name, nothing)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    yield db, TestClient(server.app)
    server.app.dependency_overrides.pop(server.get_current_user, None)


def add_plants(db, active, archived=0):
    for i in range(active):
        db.plants.docs.append({"id": f"a{i}", "user_id": "u1", "common_name": "Pothos", "is_archived": False})
    for i in range(archived):
        db.plants.docs.append({"id": f"x{i}", "user_id": "u1", "common_name": "Fern", "is_archived": True})


def add_bouquets(db, active, inactive=0):
    for i in range(active):
        db.bouquets.docs.append({"id": f"b{i}", "user_id": "u1", "name": "B", "is_active": True})
    for i in range(inactive):
        db.bouquets.docs.append({"id": f"c{i}", "user_id": "u1", "name": "C", "is_active": False})


def test_a_free_account_at_the_limit_cannot_restore_an_archived_plant(world):
    db, client = world
    db.users.docs.append({"id": "u1", "tier": "free"})
    add_plants(db, 15, archived=1)
    res = client.post("/api/plants/x0/restore")
    assert res.status_code == 403
    assert db.plants.docs[-1]["is_archived"] is True


def test_a_free_account_at_the_limit_cannot_unarchive_through_the_edit_route(world):
    db, client = world
    db.users.docs.append({"id": "u1", "tier": "free"})
    add_plants(db, 15, archived=1)
    res = client.patch("/api/plants/x0", json={"is_archived": False})
    assert res.status_code == 403
    assert db.plants.docs[-1]["is_archived"] is True


def test_a_free_account_with_room_can_still_restore(world):
    db, client = world
    db.users.docs.append({"id": "u1", "tier": "free"})
    add_plants(db, 14, archived=1)
    assert client.post("/api/plants/x0/restore").status_code == 200
    assert db.plants.docs[-1]["is_archived"] is False


def test_archiving_through_the_edit_route_is_never_blocked(world):
    db, client = world
    db.users.docs.append({"id": "u1", "tier": "free"})
    add_plants(db, 15)
    assert client.patch("/api/plants/a0", json={"is_archived": True}).status_code == 200


def test_an_account_that_is_pro_by_a_grant_is_not_held_to_fifteen_plants(world):
    db, client = world
    db.users.docs.append({"id": "u1", "tier": "free", "pro_until": FUTURE, "pro_source": "founder"})
    add_plants(db, 15)
    assert client.post("/api/plants", json={"common_name": "Monstera", "photo_url": "grove-app/uploads/u1/m.png"}).status_code == 200


def test_a_free_account_at_two_active_bouquets_cannot_reactivate_a_third(world):
    db, client = world
    db.users.docs.append({"id": "u1", "tier": "free"})
    add_bouquets(db, 2, inactive=1)
    res = client.patch("/api/bouquets/c0", json={"is_active": True})
    assert res.status_code == 403
    assert db.bouquets.docs[-1]["is_active"] is False


def test_an_account_that_is_pro_by_a_grant_can_have_three_active_bouquets(world):
    db, client = world
    db.users.docs.append({"id": "u1", "tier": "free", "pro_until": FUTURE, "pro_source": "founder"})
    add_bouquets(db, 2)
    assert client.post("/api/bouquets", json={"name": "Third"}).status_code == 200
    limits = client.get("/api/bouquets/limits").json()
    assert limits["max_active"] is None and limits["can_create"] is True
