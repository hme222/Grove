"""Deleting an account removes the person's own data and nothing that belongs to someone else.

The route re-checks who is asking (the password, or a fresh Google/Apple sign-in for accounts that have none),
removes stored photos first and the account last, so a failure part-way can simply be tried again.
"""
import json
import logging
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import rate_limit  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402

PER_USER = [
    "plants", "care_logs", "rooms", "goals", "streaks", "check_ins", "user_missions", "notifications", "wishlist_items",
    "want_list", "water_rounds", "user_badges", "user_unlocks", "photo_validations", "portfolio_items",
    "experiment_events", "ai_usage", "email_tokens", "password_reset_tokens", "kudos", "reactions", "comments", "posts",
    "files", "bouquets", "bouquet_flowers", "bouquet_care_logs", "grove_members", "grove_invites", "grove_messages",
    "groves", "swaps", "swap_messages", "swap_interests", "swap_passes", "waitlist", "admin_audit",
]
PASSWORD = "moss-fern-71"


def rows(db, name, **where):
    return [d for d in getattr(db, name).docs if all(d.get(k) == v for k, v in where.items())]


@pytest.fixture
def world(monkeypatch):
    rate_limit.reset()
    db = FakeDb()
    for name in PER_USER:
        if not hasattr(db, name):
            setattr(db, name, Collection())
    db.users.docs += [
        {"id": "u1", "username": "maya", "email": "maya@x.com", "password_hash": auth.hash_password(PASSWORD), "token_version": 0},
        {"id": "u2", "username": "sam", "email": "sam@x.com", "token_version": 0},
        {"id": "u3", "username": "lee", "email": "lee@x.com", "token_version": 0},
    ]
    # Maya's own things
    db.plants.docs += [{"id": "p1", "user_id": "u1"}, {"id": "p2", "user_id": "u1"},
                       {"id": "p9", "user_id": "u2", "propagated_from_user_id": "u1"}, {"id": "p8", "user_id": "u2"}]
    for name in ("care_logs", "rooms", "goals", "streaks", "check_ins", "user_missions", "notifications", "wishlist_items",
                 "want_list", "water_rounds", "user_badges", "user_unlocks", "photo_validations", "portfolio_items",
                 "experiment_events", "ai_usage", "email_tokens", "password_reset_tokens", "files", "swap_passes"):
        getattr(db, name).docs += [{"id": f"{name}-mine", "user_id": "u1"}, {"id": f"{name}-theirs", "user_id": "u2"}]
    db.notifications.docs.append({"id": "n-about-maya", "user_id": "u2", "actor_id": "u1"})
    db.bouquets.docs += [{"id": "b1", "user_id": "u1"}, {"id": "b2", "user_id": "u2"}]
    db.bouquet_flowers.docs += [{"id": "f1", "bouquet_id": "b1"}, {"id": "f2", "bouquet_id": "b2"}]
    db.bouquet_care_logs.docs += [{"id": "bl1", "bouquet_id": "b1"}, {"id": "bl2", "bouquet_id": "b2"}]
    # Community: Maya's post with Sam's reactions, and Sam's post with Maya's
    db.posts.docs += [{"id": "post1", "user_id": "u1", "kudos_count": 1, "comment_count": 1},
                      {"id": "post2", "user_id": "u2", "kudos_count": 3, "comment_count": 2}]
    db.comments.docs += [{"id": "c1", "post_id": "post1", "user_id": "u2"}, {"id": "c2", "post_id": "post2", "user_id": "u1"},
                         {"id": "c3", "post_id": "post2", "user_id": "u3"}]
    db.kudos.docs += [{"id": "k1", "post_id": "post1", "user_id": "u2"}, {"id": "k2", "post_id": "post2", "user_id": "u1"}]
    db.reactions.docs += [{"id": "r1", "post_id": "post1", "user_id": "u2"}, {"id": "r2", "post_id": "post2", "user_id": "u1"}]
    # Groves: g1 has others in it and Maya is its only admin; g2 is Maya alone
    db.groves.docs += [{"id": "g1", "created_by": "u1"}, {"id": "g2", "created_by": "u1"}]
    db.grove_members.docs += [
        {"id": "m1", "grove_id": "g1", "user_id": "u1", "role": "admin", "joined_at": "2026-01-01"},
        {"id": "m2", "grove_id": "g1", "user_id": "u3", "role": "member", "joined_at": "2026-02-01"},
        {"id": "m3", "grove_id": "g1", "user_id": "u2", "role": "member", "joined_at": "2026-03-01"},
        {"id": "m4", "grove_id": "g2", "user_id": "u1", "role": "admin", "joined_at": "2026-01-01"},
    ]
    db.grove_messages.docs += [{"id": "gm1", "grove_id": "g1", "user_id": "u1"}, {"id": "gm2", "grove_id": "g1", "user_id": "u2"},
                               {"id": "gm3", "grove_id": "g2", "user_id": "u1"}]
    db.grove_invites.docs += [{"id": "i1", "grove_id": "g1", "created_by": "u1"}, {"id": "i2", "grove_id": "g2", "created_by": "u1"}]
    # Swaps
    db.swaps.docs += [{"id": "s1", "user_a": "u1", "user_b": "u2"}, {"id": "s2", "user_a": "u2", "user_b": "u3"}]
    db.swap_messages.docs += [{"id": "sm1", "swap_id": "s1", "sender_id": "u2"}, {"id": "sm2", "swap_id": "s2", "sender_id": "u2"}]
    db.swap_interests.docs += [{"id": "si1", "user_id": "u1", "owner_id": "u2"}, {"id": "si2", "user_id": "u2", "owner_id": "u1"},
                               {"id": "si3", "user_id": "u2", "owner_id": "u3"}]
    db.waitlist.docs += [{"id": "w1", "email": "maya@x.com"}, {"id": "w2", "email": "sam@x.com"}]
    db.admin_audit.docs.append({"id": "a1", "actor_id": "u1", "action": "something"})
    monkeypatch.setattr(server, "db", db)

    removed_files = []

    async def fake_delete_files(user_id):
        removed_files.append(user_id)

    monkeypatch.setattr(server, "delete_user_files", fake_delete_files)
    db.removed_files = removed_files
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "maya@x.com"}
    yield db, TestClient(server.app)
    server.app.dependency_overrides.pop(server.get_current_user, None)


def delete(client, **body):
    return client.post("/api/users/me/delete", json=body)


# ---------- who may do it ----------

def test_without_the_password_nothing_is_deleted(world):
    db, client = world
    for body in ({}, {"current_password": "wrong-pass-1"}):
        res = delete(client, **body)
        assert res.status_code == 403
    assert rows(db, "users", id="u1") and rows(db, "plants", user_id="u1") and db.removed_files == []


def test_an_account_that_signs_in_with_google_needs_a_fresh_google_sign_in(world, monkeypatch):
    db, client = world
    me = rows(db, "users", id="u1")[0]
    me.pop("password_hash")
    me["sso_google_sub"] = "g-123"
    claims = {"sub": "g-123", "email": "maya@x.com", "email_verified": True, "name": None}
    monkeypatch.setattr(server.sso_mod, "verify_id_token", lambda provider, token: claims)
    assert delete(client, current_password=PASSWORD).status_code == 403   # no password to give
    assert delete(client).status_code == 403                               # nothing to show
    claims["sub"] = "someone-else"
    assert delete(client, provider="google", id_token="t").status_code == 403
    assert rows(db, "users", id="u1")
    claims["sub"] = "g-123"
    assert delete(client, provider="google", id_token="t").status_code == 200
    assert not rows(db, "users", id="u1")


def test_an_account_made_through_google_has_a_password_nobody_knows_so_the_sign_in_is_what_counts(world, monkeypatch):
    db, client = world
    me = rows(db, "users", id="u1")[0]
    me["password_hash"] = auth.hash_password("random-value-nobody-holds")  # what a Google or Apple sign-up stores
    me["sso_apple_sub"] = "a-456"
    claims = {"sub": "a-456", "email": "maya@x.com", "email_verified": True, "name": None}
    monkeypatch.setattr(server.sso_mod, "verify_id_token", lambda provider, token: claims)
    assert delete(client, current_password=PASSWORD).status_code == 403
    assert delete(client, provider="google", id_token="t").status_code == 403   # a provider this account never used
    assert delete(client, provider="apple", id_token="t").status_code == 200


def test_me_says_which_providers_the_account_signs_in_with_and_never_the_hash(world):
    db, client = world
    rows(db, "users", id="u1")[0]["sso_google_sub"] = "g-1"
    body = client.get("/api/users/me").json()
    assert body["sign_in_providers"] == ["google"]
    assert "password_hash" not in body and "sso_google_sub" not in body


def test_guessing_the_password_is_limited(world):
    _, client = world
    codes = [delete(client, current_password=f"guess-number-{i}").status_code for i in range(8)]
    assert 429 in codes


# ---------- what goes ----------

def test_everything_that_is_the_persons_own_is_removed(world):
    db, client = world
    res = delete(client, current_password=PASSWORD)
    assert res.status_code == 200 and res.json()["deleted"] is True
    assert not rows(db, "users", id="u1")
    for name in ("plants", "care_logs", "rooms", "goals", "streaks", "check_ins", "user_missions", "notifications",
                 "wishlist_items", "want_list", "water_rounds", "user_badges", "user_unlocks", "photo_validations",
                 "portfolio_items", "experiment_events", "ai_usage", "email_tokens", "password_reset_tokens", "files",
                 "swap_passes", "posts", "comments", "kudos", "reactions", "bouquets", "grove_members", "grove_messages"):
        assert not rows(db, name, user_id="u1"), name
    assert not rows(db, "bouquet_flowers", bouquet_id="b1") and not rows(db, "bouquet_care_logs", bouquet_id="b1")
    assert not rows(db, "waitlist", email="maya@x.com")
    assert db.removed_files == ["u1"]


def test_what_others_wrote_about_the_persons_posts_goes_with_the_post(world):
    db, client = world
    delete(client, current_password=PASSWORD)
    for name in ("comments", "kudos", "reactions"):
        assert not rows(db, name, post_id="post1"), name
    assert not rows(db, "notifications", actor_id="u1")  # "Maya liked your post", sent to someone else


def test_the_persons_comments_and_kudos_on_other_posts_go_and_the_counts_follow(world):
    db, client = world
    delete(client, current_password=PASSWORD)
    post2 = rows(db, "posts", id="post2")[0]
    assert post2["kudos_count"] == 2 and post2["comment_count"] == 1
    assert [c["id"] for c in rows(db, "comments", post_id="post2")] == ["c3"]


def test_swaps_and_their_messages_go_but_other_peoples_swaps_stay(world):
    db, client = world
    delete(client, current_password=PASSWORD)
    assert [s["id"] for s in db.swaps.docs] == ["s2"]
    assert [m["id"] for m in db.swap_messages.docs] == ["sm2"]
    assert [i["id"] for i in db.swap_interests.docs] == ["si3"]  # interest in or from Maya, both gone


def test_other_peoples_things_are_untouched(world):
    db, client = world
    delete(client, current_password=PASSWORD)
    assert {p["id"] for p in db.plants.docs} == {"p9", "p8"}
    assert rows(db, "users", id="u2") and rows(db, "users", id="u3")
    assert rows(db, "bouquets", id="b2") and rows(db, "waitlist", email="sam@x.com") and rows(db, "care_logs", user_id="u2")
    assert rows(db, "grove_messages", id="gm2")
    assert rows(db, "plants", id="p9")[0]["propagated_from_user_id"] is None  # a cutting from Maya no longer points at her


def test_a_grove_with_others_in_it_gets_a_new_admin_and_a_grove_with_nobody_left_goes(world):
    db, client = world
    delete(client, current_password=PASSWORD)
    g1 = {m["user_id"]: m["role"] for m in rows(db, "grove_members", grove_id="g1")}
    assert g1 == {"u3": "admin", "u2": "member"}            # the longest-standing member takes over
    assert rows(db, "groves", id="g1")[0]["created_by"] == "u3"
    assert not rows(db, "groves", id="g2") and not rows(db, "grove_members", grove_id="g2")
    assert not rows(db, "grove_messages", grove_id="g2") and not rows(db, "grove_invites", grove_id="g2")
    assert not rows(db, "grove_invites", created_by="u1")


def test_a_grove_that_already_has_another_admin_keeps_its_roles(world):
    db, client = world
    rows(db, "grove_members", id="m3")[0]["role"] = "admin"
    delete(client, current_password=PASSWORD)
    assert {m["user_id"]: m["role"] for m in rows(db, "grove_members", grove_id="g1")} == {"u3": "member", "u2": "admin"}


def test_the_admin_audit_trail_is_kept(world):
    db, client = world
    delete(client, current_password=PASSWORD)
    assert rows(db, "admin_audit", id="a1")


# ---------- after ----------

def test_the_old_sign_in_stops_working_at_once(world):
    db, client = world
    token = auth.create_access_token("u1", "maya@x.com", 0)
    server.app.dependency_overrides.pop(server.get_current_user, None)
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/users/me", headers=headers).status_code == 200
    assert client.post("/api/users/me/delete", json={"current_password": PASSWORD}, headers=headers).status_code == 200
    assert client.get("/api/users/me", headers=headers).status_code == 401


def test_the_same_email_can_sign_up_again_afterwards(world):
    db, client = world
    delete(client, current_password=PASSWORD)
    server.app.dependency_overrides.pop(server.get_current_user, None)
    res = client.post("/api/auth/register", json={"email": "maya@x.com", "password": "another-fern-82"})
    assert res.status_code != 400 and "already" not in res.text.lower()


def test_the_deletion_is_logged_without_the_email(world, caplog):
    _, client = world
    caplog.set_level(logging.INFO, logger="security")
    delete(client, current_password=PASSWORD)
    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == "security"]
    assert any(e.get("event") == "account.deleted" and e.get("user_id") == "u1" for e in events)
    assert "maya@x.com" not in " ".join(r.getMessage() for r in caplog.records)


# ---------- when something goes wrong ----------

def test_if_removing_photos_fails_the_account_stays_so_it_can_be_tried_again(world, monkeypatch):
    db, client = world

    async def boom(user_id):
        raise RuntimeError("storage down")

    monkeypatch.setattr(server, "delete_user_files", boom)
    res = delete(client, current_password=PASSWORD)
    assert res.status_code == 502
    assert "try again" in res.text.lower()
    assert rows(db, "users", id="u1") and rows(db, "plants", user_id="u1")
    monkeypatch.setattr(server, "delete_user_files", lambda user_id: _ok())
    assert delete(client, current_password=PASSWORD).status_code == 200


async def _ok():
    return None
