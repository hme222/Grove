"""A plant is on the swap deck only when its owner listed it, and the owner's location only shows if they chose to
share it. Both start off, so nobody is on the deck or located by default."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

from fakes import Collection, FakeDb  # noqa: E402


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    for name in ("swap_passes", "swap_interests"):
        setattr(db, name, Collection())
    db.users.docs.append({"id": "u1", "username": "viewer"})
    db.users.docs.append({"id": "u2", "username": "owner", "display_name": "Owner", "location": "Portland, OR"})
    monkeypatch.setattr(server, "db", db)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    yield db, TestClient(server.app)
    server.app.dependency_overrides.pop(server.get_current_user, None)


def plant(db, pid, owner="u2", **kw):
    db.plants.docs.append({"id": pid, "user_id": owner, "common_name": "Pothos", "photo_url": f"grove-app/uploads/{owner}/{pid}.png",
                           "created_at": "2026-01-01", **kw})


def deck_ids(client):
    return [c["plant_id"] for c in client.get("/api/swap/deck").json()["cards"]]


def test_only_plants_their_owner_listed_are_on_the_deck(world):
    db, client = world
    plant(db, "listed", offered_for_swap=True)
    plant(db, "plain")
    plant(db, "off", offered_for_swap=False)
    plant(db, "archived", offered_for_swap=True, is_archived=True)
    assert deck_ids(client) == ["listed"]


def test_an_owners_location_is_hidden_unless_they_chose_to_share_it(world):
    db, client = world
    plant(db, "listed", offered_for_swap=True)
    assert client.get("/api/swap/deck").json()["cards"][0]["owner_location"] == ""
    db.users.docs[1]["share_location_for_swap"] = True
    assert client.get("/api/swap/deck").json()["cards"][0]["owner_location"] == "Portland, OR"


def test_an_owner_can_list_and_unlist_their_own_plant(world):
    db, client = world
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u2", "email": "o@b.c"}
    plant(db, "p1")
    assert client.patch("/api/plants/p1", json={"offered_for_swap": True}).status_code == 200
    assert db.plants.docs[0]["offered_for_swap"] is True
    assert client.patch("/api/plants/p1", json={"offered_for_swap": False}).status_code == 200
    assert db.plants.docs[0]["offered_for_swap"] is False


def test_someone_else_cannot_list_a_plant_they_do_not_own(world):
    db, client = world
    plant(db, "p1")
    assert client.patch("/api/plants/p1", json={"offered_for_swap": True}).status_code == 404
    assert not db.plants.docs[0].get("offered_for_swap")


def test_the_location_choice_is_saved_through_the_profile_route(world):
    db, client = world
    assert client.patch("/api/users/me", json={"share_location_for_swap": True}).status_code == 200
    assert db.users.docs[0]["share_location_for_swap"] is True


def test_a_new_plant_is_not_listed(world, monkeypatch):
    db, client = world

    async def nothing(*a, **k):
        return None

    for name in ("check_and_award_badges", "record_check_in", "find_library_species"):
        if hasattr(server, name):
            monkeypatch.setattr(server, name, nothing)
    res = client.post("/api/plants", json={"common_name": "Monstera", "photo_url": "grove-app/uploads/u1/m.png"})
    assert res.status_code == 200
    assert db.plants.docs[-1]["offered_for_swap"] is False
