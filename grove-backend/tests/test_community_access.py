"""Who can read a grove's members and feed, and who can see, comment on or react to a post."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

from fakes import Collection, FakeDb  # noqa: E402


def member(grove_id, user_id, role="member"):
    return {"id": f"{grove_id}-{user_id}", "grove_id": grove_id, "user_id": user_id, "role": role}


@pytest.fixture
def world(monkeypatch):
    """u1 is the viewer. u2 wrote post p2. g_public and g_private both have u2; u1 is in none of them yet."""
    db = FakeDb()
    for name in ("groves", "grove_members", "posts", "comments", "reactions", "kudos", "notifications"):
        setattr(db, name, Collection())
    for uid in ("u1", "u2", "u3"):
        db.users.docs.append({"id": uid, "username": uid, "display_name": uid.upper()})
    db.groves.docs += [
        {"id": "g_public", "name": "Open", "is_private": False},
        {"id": "g_private", "name": "Closed", "is_private": True},
    ]
    db.grove_members.docs += [member("g_public", "u2"), member("g_private", "u2"), member("g_other", "u3")]
    db.posts.docs.append({"id": "p2", "user_id": "u2", "caption": "My pothos", "created_at": "2026-12-01T00:00:00+00:00"})
    monkeypatch.setattr(server, "db", db)

    async def noop(*a, **k):
        return None

    async def allowed(user_id):
        return None

    monkeypatch.setattr(server, "require_can_take_part", allowed)
    monkeypatch.setattr(server, "create_notification", noop)
    monkeypatch.setattr(server, "check_and_award_badges", noop)
    monkeypatch.setattr(server.missions_mod, "on_community_action", noop)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    yield db
    server.app.dependency_overrides.pop(server.get_current_user, None)


def join(db, grove_id, user_id="u1"):
    db.grove_members.docs.append(member(grove_id, user_id))


# ---------- groves ----------

@pytest.mark.parametrize("tail", ["members", "feed"])
def test_a_private_grove_is_closed_to_someone_who_is_not_in_it(world, tail):
    assert TestClient(server.app).get(f"/api/groves/g_private/{tail}").status_code == 404


@pytest.mark.parametrize("tail", ["members", "feed"])
def test_a_member_can_read_a_private_grove(world, tail):
    join(world, "g_private")
    assert TestClient(server.app).get(f"/api/groves/g_private/{tail}").status_code == 200


@pytest.mark.parametrize("tail", ["members", "feed"])
def test_a_public_grove_can_be_read_by_anyone_signed_in(world, tail):
    assert TestClient(server.app).get(f"/api/groves/g_public/{tail}").status_code == 200


@pytest.mark.parametrize("tail", ["members", "feed"])
def test_a_grove_that_does_not_exist_is_a_404(world, tail):
    assert TestClient(server.app).get(f"/api/groves/nope/{tail}").status_code == 404


# ---------- posts ----------

POST_READS = ["/api/posts/p2", "/api/posts/p2/comments", "/api/posts/p2/reactions"]


@pytest.mark.parametrize("url", POST_READS)
def test_a_post_from_someone_you_share_no_grove_with_is_not_found(world, url):
    assert TestClient(server.app).get(url).status_code == 404


@pytest.mark.parametrize("url", POST_READS)
def test_a_post_from_someone_in_your_grove_can_be_read(world, url):
    join(world, "g_public")
    assert TestClient(server.app).get(url).status_code == 200


@pytest.mark.parametrize("url", POST_READS)
def test_your_own_post_can_always_be_read(world, url):
    world.posts.docs.append({"id": "mine", "user_id": "u1", "caption": "x", "created_at": "2026-12-01T00:00:00+00:00"})
    assert TestClient(server.app).get(url.replace("p2", "mine")).status_code == 200


def test_leaving_the_grove_closes_the_post_again(world):
    join(world, "g_public")
    client = TestClient(server.app)
    assert client.get("/api/posts/p2").status_code == 200
    world.grove_members.docs[:] = [m for m in world.grove_members.docs if m["user_id"] != "u1"]
    assert client.get("/api/posts/p2").status_code == 404


def test_you_cannot_comment_on_a_post_you_cannot_see(world):
    res = TestClient(server.app).post("/api/posts/p2/comments", json={"body": "hi"})
    assert res.status_code == 404
    assert world.comments.docs == []


def test_you_can_comment_on_a_post_in_your_grove(world):
    join(world, "g_public")
    res = TestClient(server.app).post("/api/posts/p2/comments", json={"body": "hi"})
    assert res.status_code == 200
    assert len(world.comments.docs) == 1


def test_you_cannot_react_to_or_give_kudos_on_a_post_you_cannot_see(world):
    client = TestClient(server.app)
    assert client.post("/api/posts/p2/reactions", json={"type": "leaf"}).status_code == 404
    assert client.post("/api/posts/p2/kudos").status_code == 404
    assert world.reactions.docs == [] and world.kudos.docs == []


def test_you_can_react_and_give_kudos_in_your_grove(world):
    join(world, "g_public")
    client = TestClient(server.app)
    assert client.post("/api/posts/p2/reactions", json={"type": "leaf"}).status_code == 200
    assert client.post("/api/posts/p2/kudos").status_code == 200
