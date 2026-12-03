"""The privacy toggles do something. `profile_public` (off for new accounts) decides whether other people see your
display name and avatar, or only your username. `collection_public` decides whether your plants listed for swap can
be seen. People always see their own details. `care_public` has nothing to hide yet: no screen shows one person's
care history to another."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    for name in ("groves", "grove_members", "posts", "kudos", "grove_messages", "swap_passes", "swap_interests", "comments",
                 "bouquets"):
        setattr(db, name, Collection())
    db.users.docs.extend([
        {"id": "u1", "username": "viewer", "display_name": "Viewer V", "avatar_url": "me.png", "profile_public": False,
         "collection_public": True, "token_version": 0},
        {"id": "u2", "username": "owner", "display_name": "Owner O", "avatar_url": "owner.png", "profile_public": False,
         "collection_public": True, "location": "Portland", "token_version": 0},
    ])
    db.groves.docs.append({"id": "g1", "name": "G", "is_private": False})
    db.grove_members.docs.extend([{"grove_id": "g1", "user_id": "u1", "role": "member"},
                                  {"grove_id": "g1", "user_id": "u2", "role": "member"}])
    monkeypatch.setattr(server, "db", db)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    yield db, TestClient(server.app)
    server.app.dependency_overrides.pop(server.get_current_user, None)


def people(db, **who):
    for uid, public in who.items():
        next(u for u in db.users.docs if u["id"] == uid)["profile_public"] = public


def test_a_private_profile_shows_only_a_username_in_the_member_list(world):
    db, client = world
    members = {m["user_id"]: m for m in client.get("/api/groves/g1/members").json()}
    assert members["u2"]["username"] == "owner"
    assert members["u2"]["display_name"] == "" and members["u2"]["avatar_url"] == ""


def test_a_public_profile_shows_its_name_and_avatar(world):
    db, client = world
    people(db, u2=True)
    members = {m["user_id"]: m for m in client.get("/api/groves/g1/members").json()}
    assert members["u2"]["display_name"] == "Owner O" and members["u2"]["avatar_url"] == "owner.png"


def test_people_always_see_their_own_name_and_avatar(world):
    db, client = world
    members = {m["user_id"]: m for m in client.get("/api/groves/g1/members").json()}
    assert members["u1"]["display_name"] == "Viewer V" and members["u1"]["avatar_url"] == "me.png"


def test_the_grove_feed_follows_the_same_rule(world):
    db, client = world
    db.posts.docs.append({"id": "p1", "user_id": "u2", "created_at": "2026-01-01"})
    post = client.get("/api/groves/g1/feed").json()["posts"][0]
    assert post["username"] == "owner" and post["display_name"] == ""
    people(db, u2=True)
    assert client.get("/api/groves/g1/feed").json()["posts"][0]["display_name"] == "Owner O"


def test_the_chat_follows_the_same_rule(world):
    db, client = world
    db.grove_messages.docs.append({"id": "m1", "grove_id": "g1", "user_id": "u2", "body": "hi", "is_deleted": False,
                                   "created_at": "2026-01-01"})
    out = client.get("/api/groves/g1/messages").json()["items"][0]
    assert out["author_username"] == "owner"
    assert out["author_display_name"] == "" and out["author_avatar_url"] == ""


def test_swap_cards_follow_the_same_rule_and_hide_plants_of_a_private_collection(world):
    db, client = world
    for name in ("swap_passes", "swap_interests"):
        pass
    db.plants.docs.append({"id": "p", "user_id": "u2", "common_name": "Fern", "photo_url": "grove-app/uploads/u2/f.png",
                           "offered_for_swap": True, "created_at": "2026-01-01"})
    card = client.get("/api/swap/deck").json()["cards"][0]
    assert card["owner_username"] == "owner" and card["owner_display_name"] == ""
    next(u for u in db.users.docs if u["id"] == "u2")["collection_public"] = False
    assert client.get("/api/swap/deck").json()["cards"] == []


def test_the_cover_photo_of_a_plant_in_a_private_collection_is_not_readable_by_others(world, monkeypatch):
    db, client = world
    db.users.docs[1]["collection_public"] = False
    db.plants.docs.append({"id": "p", "user_id": "u2", "photo_url": "grove-app/uploads/u2/f.png", "offered_for_swap": True})
    monkeypatch.setattr(server, "get_object", lambda path: (b"\x89PNG\r\n\x1a\n", "image/png"))
    server.app.dependency_overrides.pop(server.get_current_user, None)
    headers = {"Authorization": "Bearer " + auth.create_access_token("u1", "a@b.co", 0)}
    assert client.get("/api/files/grove-app/uploads/u2/f.png", headers=headers).status_code == 404
    db.users.docs[1]["collection_public"] = True
    assert client.get("/api/files/grove-app/uploads/u2/f.png", headers=headers).status_code == 200
