"""A file can be read by its owner, and by other people only where the app already shows it to them: a plant listed
for swap (its cover photo), a post or comment they can see, a grove they are in, or a shared bouquet page."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402

MINE = "grove-app/uploads/u1/mine.png"
THEIRS = "grove-app/uploads/u2/theirs.png"


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    for name in ("bouquets", "posts", "comments", "grove_members", "grove_messages"):
        setattr(db, name, Collection())
    db.users.docs.append({"id": "u1", "token_version": 0})
    db.users.docs.append({"id": "u2", "token_version": 0})
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(server, "get_object", lambda path: (b"\x89PNG\r\n\x1a\n", "image/png"))
    return db, TestClient(server.app)


def as_u1():
    return {"Authorization": "Bearer " + auth.create_access_token("u1", "a@b.co", 0)}


def read(client, path, **kw):
    return client.get(f"/api/files/{path}", **kw)


def test_the_owner_can_read_their_own_file(world):
    _, client = world
    assert read(client, MINE, headers=as_u1()).status_code == 200


def test_someone_else_cannot_read_a_private_file_even_when_signed_in(world):
    _, client = world
    assert read(client, THEIRS, headers=as_u1()).status_code == 404


def test_a_file_token_holder_is_held_to_the_same_rule(world):
    _, client = world
    token = auth.create_file_token("u1")
    assert read(client, MINE, params={"ft": token}).status_code == 200
    assert read(client, THEIRS, params={"ft": token}).status_code == 404


def test_the_cover_photo_of_a_plant_listed_for_swap_can_be_read(world):
    db, client = world
    db.plants.docs.append({"id": "p", "user_id": "u2", "photo_url": THEIRS, "offered_for_swap": True})
    assert read(client, THEIRS, headers=as_u1()).status_code == 200


def test_an_unlisted_or_archived_plants_photo_stays_private(world):
    db, client = world
    db.plants.docs.append({"id": "p", "user_id": "u2", "photo_url": THEIRS, "offered_for_swap": False})
    assert read(client, THEIRS, headers=as_u1()).status_code == 404
    db.plants.docs[0].update(offered_for_swap=True, is_archived=True)
    assert read(client, THEIRS, headers=as_u1()).status_code == 404


def test_a_post_photo_is_readable_by_people_who_share_a_grove_with_the_author(world):
    db, client = world
    db.posts.docs.append({"id": "post1", "user_id": "u2", "photo_url": THEIRS})
    assert read(client, THEIRS, headers=as_u1()).status_code == 404
    db.grove_members.docs.extend([{"grove_id": "g", "user_id": "u1"}, {"grove_id": "g", "user_id": "u2"}])
    assert read(client, THEIRS, headers=as_u1()).status_code == 200


def test_a_comment_photo_follows_the_post_it_is_on(world):
    db, client = world
    db.posts.docs.append({"id": "post1", "user_id": "u2"})
    db.comments.docs.append({"id": "c1", "post_id": "post1", "user_id": "u2", "photo_url": THEIRS})
    assert read(client, THEIRS, headers=as_u1()).status_code == 404
    db.grove_members.docs.extend([{"grove_id": "g", "user_id": "u1"}, {"grove_id": "g", "user_id": "u2"}])
    assert read(client, THEIRS, headers=as_u1()).status_code == 200


def test_a_grove_chat_photo_is_readable_only_by_members_of_that_grove(world):
    db, client = world
    db.grove_messages.docs.append({"id": "m", "grove_id": "g", "user_id": "u2", "photo_path": THEIRS, "is_deleted": False})
    assert read(client, THEIRS, headers=as_u1()).status_code == 404
    db.grove_members.docs.append({"grove_id": "g", "user_id": "u1"})
    assert read(client, THEIRS, headers=as_u1()).status_code == 200


def test_a_shared_bouquet_photo_is_still_open_to_visitors_with_no_account(world):
    db, client = world
    db.bouquets.docs.append({"id": "b", "user_id": "u2", "photo_url": THEIRS})
    assert read(client, THEIRS).status_code == 200


def test_a_signed_out_visitor_gets_a_401_for_anything_else(world):
    _, client = world
    assert read(client, THEIRS).status_code == 401
