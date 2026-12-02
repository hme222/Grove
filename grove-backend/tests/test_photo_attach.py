"""A photo can only be attached to a plant, post, comment, message or portfolio item if it is your own upload."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import storage  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402

OWN = "grove-app/uploads/u1/own.png"
OLD_PREFIX_OWN = "emergent/uploads/u1/own.png"
THEIRS = "grove-app/uploads/u2/theirs.png"


def test_a_path_is_yours_by_the_owner_folder_whatever_the_app_prefix():
    assert storage.owns_path(OWN, "u1")
    assert storage.owns_path(OLD_PREFIX_OWN, "u1")
    assert not storage.owns_path(THEIRS, "u1")
    assert not storage.owns_path("grove-app/uploads/u1/../u2/theirs.png", "u1")
    assert not storage.owns_path("grove-app/uploads/u10/x.png", "u1")
    assert not storage.owns_path("grove-app/other/u1/x.png", "u1")
    assert not storage.owns_path("https://example.test/uploads/u1/x.png", "u1")
    assert not storage.owns_path("", "u1")


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    for name in ("groves", "grove_members", "posts", "comments", "grove_messages", "portfolio_items", "kudos"):
        setattr(db, name, Collection())
    db.users.docs.append({"id": "u1", "username": "u1", "tier": "pro"})
    db.users.docs.append({"id": "u2", "username": "u2"})
    db.posts.docs.append({"id": "p1", "user_id": "u1", "caption": "mine", "created_at": "2026-12-01T00:00:00+00:00"})
    db.groves.docs.append({"id": "g1", "name": "G", "is_private": False})
    db.grove_members.docs.append({"id": "m1", "grove_id": "g1", "user_id": "u1", "role": "member"})
    monkeypatch.setattr(server, "db", db)

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(server, "require_can_take_part", noop)
    monkeypatch.setattr(server, "create_notification", noop)
    monkeypatch.setattr(server, "check_and_award_badges", noop)
    monkeypatch.setattr(server.missions_mod, "on_community_action", noop)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    yield db
    server.app.dependency_overrides.pop(server.get_current_user, None)


PLANT = {"common_name": "Pothos", "photo_url": THEIRS}

ATTACH_ROUTES = [
    ("/api/plants", {"common_name": "Pothos", "photo_url": THEIRS}),
    ("/api/plants/batch", {"plants": [{"common_name": "Pothos", "photo_url": THEIRS}]}),
    ("/api/posts", {"caption": "hi", "photo_url": THEIRS}),
    ("/api/posts/p1/comments", {"body": "hi", "photo_url": THEIRS}),
    ("/api/groves/g1/messages", {"body": "hi", "photo_path": THEIRS}),
    ("/api/florist/portfolio", {"title": "T", "photo_url": THEIRS}),
]


@pytest.mark.parametrize("url,body", ATTACH_ROUTES)
def test_someone_elses_photo_cannot_be_attached(world, url, body):
    res = TestClient(server.app).post(url, json=body)
    assert res.status_code == 403, res.text
    assert "isn't yours" in res.json()["detail"]
    assert world.plants.docs == [] and world.comments.docs == []
    assert [p["id"] for p in world.posts.docs] == ["p1"]
    assert world.portfolio_items.docs == []


@pytest.mark.parametrize("url,body", [
    ("/api/posts", {"caption": "hi", "photo_url": "https://tracker.example.test/pixel.gif"}),
    ("/api/posts/p1/comments", {"body": "hi", "photo_url": "javascript:alert(1)"}),
])
def test_a_web_address_or_script_is_not_a_photo_to_attach(world, url, body):
    assert TestClient(server.app).post(url, json=body).status_code == 403


def test_your_own_photo_can_be_attached_to_a_post_and_a_comment(world):
    client = TestClient(server.app)
    assert client.post("/api/posts", json={"caption": "hi", "photo_url": OWN}).status_code == 200
    assert client.post("/api/posts/p1/comments", json={"body": "hi", "photo_url": OWN}).status_code == 200
    assert world.posts.docs[-1]["photo_url"] == OWN
    assert world.comments.docs[-1]["photo_url"] == OWN


def test_a_post_or_comment_with_no_photo_is_untouched(world):
    client = TestClient(server.app)
    assert client.post("/api/posts", json={"caption": "just words"}).status_code == 200
    assert client.post("/api/posts/p1/comments", json={"body": "just words"}).status_code == 200


def test_your_own_photo_can_be_sent_in_a_grove_message(world):
    res = TestClient(server.app).post("/api/groves/g1/messages", json={"body": "look", "photo_path": OWN})
    assert res.status_code == 200, res.text
