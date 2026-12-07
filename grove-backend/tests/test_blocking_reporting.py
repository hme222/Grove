"""Blocking and reporting, the App Store's rules for apps where people see each other's content.

Blocking hides two people from each other everywhere: posts, comments, group chat, member lists, swaps, notifications.
Reporting puts a post, comment, message or person in a queue that an admin works through; removing content and
suspending an account are admin actions that leave a record.
"""
import json
import logging
import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import rate_limit  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402

OLD = (datetime.now(timezone.utc) - timedelta(days=200)).isoformat()
PASSWORD = "moss-fern-71"


def user(uid, **kw):
    return {"id": uid, "username": uid, "display_name": uid.title(), "email": f"{uid}@x.com", "created_at": OLD,
            "pro_active": True, "is_verified": True, "token_version": 0, "profile_public": True,
            "password_hash": auth.hash_password(PASSWORD), **kw}


@pytest.fixture
def world(monkeypatch):
    rate_limit.reset()
    db = FakeDb()
    for name in ("swaps", "swap_interests", "swap_messages", "swap_passes", "notifications", "groves", "grove_members",
                 "grove_messages", "posts", "comments", "kudos", "reactions", "blocks", "reports", "admin_audit",
                 "grove_invites", "streaks", "user_unlocks", "user_missions", "bouquets", "check_ins"):
        if not hasattr(db, name):
            setattr(db, name, Collection())
    db.users.docs.extend([user("u1"), user("u2"), user("u3"), user("admin", is_admin=True)])
    db.groves.docs.append({"id": "g1", "name": "Ferns", "is_private": False, "created_by": "u1"})
    db.grove_members.docs.extend([
        {"id": "m1", "grove_id": "g1", "user_id": "u1", "role": "admin", "joined_at": "2026-01-01"},
        {"id": "m2", "grove_id": "g1", "user_id": "u2", "role": "member", "joined_at": "2026-01-02"},
        {"id": "m3", "grove_id": "g1", "user_id": "u3", "role": "member", "joined_at": "2026-01-03"},
    ])
    db.posts.docs.extend([
        {"id": "post1", "user_id": "u1", "caption": "mine", "kudos_count": 0, "comment_count": 0, "created_at": "2026-02-01"},
        {"id": "post2", "user_id": "u2", "caption": "from sam, rude words here", "kudos_count": 0, "comment_count": 1, "created_at": "2026-02-02"},
        {"id": "post3", "user_id": "u3", "caption": "from lee", "kudos_count": 0, "comment_count": 0, "created_at": "2026-02-03"},
    ])
    db.comments.docs.extend([
        {"id": "c1", "post_id": "post1", "user_id": "u2", "body": "hello from sam", "created_at": "2026-02-01"},
        {"id": "c2", "post_id": "post1", "user_id": "u3", "body": "hello from lee", "created_at": "2026-02-01"},
        {"id": "c3", "post_id": "post2", "user_id": "u3", "body": "lee on sam's post", "created_at": "2026-02-02"},
    ])
    db.grove_messages.docs.extend([
        {"id": "gm1", "grove_id": "g1", "user_id": "u2", "body": "sam says hi", "created_at": "2026-02-01T10:00:00", "is_deleted": False},
        {"id": "gm2", "grove_id": "g1", "user_id": "u3", "body": "lee says hi", "created_at": "2026-02-01T10:01:00", "is_deleted": False},
    ])
    db.plants.docs.extend([
        {"id": "pa", "user_id": "u1", "common_name": "Pothos", "photo_url": "x/u1.png", "offered_for_swap": True, "is_archived": False},
        {"id": "pb", "user_id": "u2", "common_name": "Fern", "photo_url": "x/u2.png", "offered_for_swap": True, "is_archived": False},
        {"id": "pc", "user_id": "u3", "common_name": "Aloe", "photo_url": "x/u3.png", "offered_for_swap": True, "is_archived": False},
    ])
    db.swaps.docs.append({"id": "s1", "user_a": "u1", "user_b": "u2", "plant_a": "pa", "plant_b": "pb", "status": "messaging",
                          "created_at": "2026-01-01", "updated_at": "2026-01-01"})
    db.swap_messages.docs.append({"id": "sm1", "swap_id": "s1", "sender_id": "u2", "body": "hey, send me money first",
                                  "is_read": False, "created_at": "2026-01-02"})
    monkeypatch.setattr(server, "db", db)

    async def nothing(*a, **k):
        return None

    for name in ("check_and_award_badges", "record_check_in", "require_can_take_part"):
        if hasattr(server, name):
            monkeypatch.setattr(server, name, nothing)
    as_user("u1")
    yield db, TestClient(server.app)
    server.app.dependency_overrides.pop(server.get_current_user, None)


def as_user(uid):
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": uid, "email": f"{uid}@x.com"}


def block(client, target):
    return client.post(f"/api/users/{target}/block")


def ids(rows, key="id"):
    return [r[key] for r in rows]


# ---------- blocking: the routes ----------

def test_blocking_someone_adds_them_to_your_list_and_unblocking_removes_them(world):
    db, client = world
    res = block(client, "u2")
    assert res.status_code == 200 and res.json()["blocked"] is True
    listed = client.get("/api/users/me/blocks").json()["blocked"]
    assert [b["user_id"] for b in listed] == ["u2"]
    assert listed[0]["username"] == "u2"
    assert "email" not in listed[0] and "password_hash" not in listed[0]
    assert client.delete("/api/users/u2/block").status_code == 200
    assert client.get("/api/users/me/blocks").json()["blocked"] == []


def test_blocking_twice_is_harmless(world):
    db, client = world
    block(client, "u2")
    assert block(client, "u2").status_code == 200
    assert len(db.blocks.docs) == 1


def test_you_cannot_block_yourself_or_someone_who_does_not_exist(world):
    _, client = world
    assert block(client, "u1").status_code == 400
    assert block(client, "nobody").status_code == 404


def test_the_block_list_is_only_yours(world):
    db, client = world
    block(client, "u2")
    as_user("u3")
    assert client.get("/api/users/me/blocks").json()["blocked"] == []


# ---------- blocking: what it hides, both ways ----------

def test_the_feed_hides_a_blocked_persons_posts_from_both_of_you(world):
    db, client = world
    block(client, "u2")
    assert "post2" not in ids(client.get("/api/feed").json()["posts"])
    assert "post3" in ids(client.get("/api/feed").json()["posts"])
    as_user("u2")
    assert "post1" not in ids(client.get("/api/feed").json()["posts"])  # they cannot see you either


def test_the_grove_feed_hides_them_too(world):
    _, client = world
    block(client, "u2")
    assert "post2" not in ids(client.get("/api/groves/g1/feed").json()["posts"])


def test_a_blocked_persons_post_is_not_found(world):
    _, client = world
    block(client, "u2")
    assert client.get("/api/posts/post2").status_code == 404
    assert client.get("/api/posts/post3").status_code == 200


def test_comments_from_a_blocked_person_are_hidden_and_they_cannot_add_more(world):
    db, client = world
    block(client, "u2")
    assert ids(client.get("/api/posts/post1/comments").json()) == ["c2"]
    as_user("u2")
    assert client.post("/api/posts/post1/comments", json={"body": "still here?"}).status_code == 404
    assert client.post("/api/posts/post1/kudos").status_code == 404
    assert client.post("/api/posts/post1/reactions", json={"type": "leaf"}).status_code == 404


def test_group_chat_and_the_member_list_leave_out_a_blocked_person(world):
    _, client = world
    block(client, "u2")
    chat = client.get("/api/groves/g1/messages").json()["items"]
    assert ids(chat) == ["gm2"]
    members = client.get("/api/groves/g1/members").json()
    assert sorted(ids(members, "user_id")) == ["u1", "u3"]


def test_the_swap_deck_and_new_interest_skip_a_blocked_person(world):
    _, client = world
    block(client, "u2")
    cards = client.get("/api/swap/deck").json()["cards"]
    assert "pb" not in ids(cards, "plant_id") and "pc" in ids(cards, "plant_id")
    assert client.post("/api/swaps/interest", json={"plant_id": "pb"}).status_code == 404


def test_an_existing_swap_with_a_blocked_person_is_cancelled_and_gone_from_both_lists(world):
    db, client = world
    db.swap_interests.docs.append({"id": "i1", "user_id": "u1", "owner_id": "u2", "plant_id": "pb", "status": "pending"})
    block(client, "u2")
    assert db.swaps.docs[0]["status"] == "cancelled"
    assert not [i for i in db.swap_interests.docs if i["owner_id"] == "u2" and i["user_id"] == "u1"]
    assert client.get("/api/swaps/matches").json()["matches"] == []
    assert client.get("/api/swaps/s1").status_code == 404
    as_user("u2")
    assert client.get("/api/swaps/matches").json()["matches"] == []
    assert client.post("/api/swaps/s1/messages", json={"body": "hello?"}).status_code == 404


def test_notifications_are_not_sent_between_blocked_people(world, monkeypatch):
    import asyncio
    db, client = world
    block(client, "u2")
    loop = asyncio.new_event_loop()  # its own loop, so no other test's loop is touched or closed
    try:
        result = loop.run_until_complete(
            server.create_notification(user_id="u1", ntype="comment_received", title="t", body="b", actor_id="u2"))
    finally:
        loop.close()
    assert result is None
    assert not [n for n in db.notifications.docs if n.get("user_id") == "u1"]


def test_unblocking_brings_everything_back(world):
    _, client = world
    block(client, "u2")
    client.delete("/api/users/u2/block")
    assert "post2" in ids(client.get("/api/feed").json()["posts"])
    assert client.get("/api/posts/post2").status_code == 200


# ---------- reporting ----------

def report(client, target_type, target_id, reason="harassment", **extra):
    return client.post("/api/reports", json={"target_type": target_type, "target_id": target_id, "reason": reason, **extra})


def test_reporting_a_post_files_it_with_who_wrote_it_and_a_copy_of_the_words(world):
    db, client = world
    res = report(client, "post", "post2", details="This is rude.")
    assert res.status_code == 200
    body = res.json()
    assert body["reported"] is True and body["user_id"] == "u2"   # so the screen can offer "block this person"
    row = db.reports.docs[0]
    assert row["reporter_id"] == "u1" and row["target_user_id"] == "u2" and row["target_type"] == "post"
    assert row["status"] == "open" and row["reason"] == "harassment"
    assert "rude words" in row["snapshot"]          # kept even if the author later edits or deletes it
    assert row["details"] == "This is rude."


@pytest.mark.parametrize("target_type,target_id,author", [
    ("comment", "c2", "u3"), ("grove_message", "gm2", "u3"), ("swap_message", "sm1", "u2"), ("user", "u3", "u3"),
])
def test_comments_chat_messages_swap_messages_and_people_can_be_reported(world, target_type, target_id, author):
    db, client = world
    res = report(client, target_type, target_id, reason="spam")
    assert res.status_code == 200 and res.json()["user_id"] == author
    assert db.reports.docs[0]["target_type"] == target_type


def test_the_same_thing_reported_twice_is_one_report(world):
    db, client = world
    report(client, "post", "post2")
    again = report(client, "post", "post2", reason="spam")
    assert again.status_code == 200 and again.json()["already_reported"] is True
    assert len(db.reports.docs) == 1


def test_you_cannot_report_your_own_content_or_yourself(world):
    _, client = world
    assert report(client, "post", "post1").status_code == 400
    assert report(client, "user", "u1").status_code == 400


def test_you_cannot_report_what_you_cannot_see(world):
    db, client = world
    db.posts.docs.append({"id": "hidden", "user_id": "outsider", "body": "x", "created_at": "2026-02-04"})
    assert report(client, "post", "hidden").status_code == 404
    assert report(client, "post", "nope").status_code == 404
    assert report(client, "swap_message", "sm-not-mine").status_code == 404
    assert report(client, "user", "nobody").status_code == 404


def test_the_reason_must_be_one_of_the_choices_and_details_are_short(world):
    _, client = world
    assert report(client, "post", "post2", reason="because").status_code == 422
    assert report(client, "post", "post2", details="x" * 2000).status_code == 422
    assert report(client, "photo", "post2").status_code == 422


def test_reports_are_limited_so_the_queue_cannot_be_flooded(world):
    db, client = world
    for i in range(12):
        db.posts.docs.append({"id": f"p-{i}", "user_id": "u3", "body": "x", "created_at": "2026-02-05"})
    codes = [report(client, "post", f"p-{i}").status_code for i in range(12)]
    assert 429 in codes and codes[:10] == [200] * 10


def test_a_report_is_logged_with_ids_and_never_the_words(world, caplog):
    _, client = world
    caplog.set_level(logging.INFO, logger="security")
    report(client, "post", "post2")
    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == "security"]
    assert any(e.get("event") == "report.created" and e.get("target_user_id") == "u2" for e in events)
    assert "rude words" not in " ".join(r.getMessage() for r in caplog.records)


# ---------- the admin queue ----------

def open_report(db, target_type="post", target_id="post2", target_user="u2", rid="r1", **kw):
    db.reports.docs.append({"id": rid, "reporter_id": "u1", "target_type": target_type, "target_id": target_id,
                            "target_user_id": target_user, "reason": "harassment", "details": "", "snapshot": "words",
                            "status": "open", "created_at": "2026-02-10", **kw})


def test_only_admins_can_see_or_work_the_queue(world):
    db, client = world
    open_report(db)
    assert client.get("/api/admin/reports").status_code == 403
    assert client.post("/api/admin/reports/r1/resolve", json={"action": "dismiss"}).status_code == 403
    as_user("admin")
    assert ids(client.get("/api/admin/reports").json()["reports"]) == ["r1"]


def test_the_queue_shows_open_reports_oldest_first_and_can_show_the_rest(world):
    db, client = world
    open_report(db, rid="r-new", created_at="2026-02-12")
    open_report(db, rid="r-old", created_at="2026-02-10")
    open_report(db, rid="r-done", created_at="2026-02-09", status="resolved")
    as_user("admin")
    assert ids(client.get("/api/admin/reports").json()["reports"]) == ["r-old", "r-new"]
    assert ids(client.get("/api/admin/reports?status=resolved").json()["reports"]) == ["r-done"]


def test_dismissing_a_report_closes_it_and_changes_nothing_else(world):
    db, client = world
    open_report(db)
    as_user("admin")
    res = client.post("/api/admin/reports/r1/resolve", json={"action": "dismiss", "note": "Not against the rules."})
    assert res.status_code == 200
    row = db.reports.docs[0]
    assert row["status"] == "resolved" and row["action"] == "dismiss" and row["resolved_by"] == "admin" and row["resolved_at"]
    assert any(p["id"] == "post2" for p in db.posts.docs)


def test_removing_a_post_removes_it_and_what_hangs_off_it(world):
    db, client = world
    open_report(db)
    as_user("admin")
    assert client.post("/api/admin/reports/r1/resolve", json={"action": "remove_content"}).status_code == 200
    assert not [p for p in db.posts.docs if p["id"] == "post2"]
    assert not [c for c in db.comments.docs if c["post_id"] == "post2"]
    assert db.reports.docs[0]["snapshot"] == "words"  # the evidence stays with the report


def test_removing_a_comment_keeps_the_post_count_honest(world):
    db, client = world
    open_report(db, "comment", "c1", "u2")
    db.posts.docs[0]["comment_count"] = 2
    as_user("admin")
    client.post("/api/admin/reports/r1/resolve", json={"action": "remove_content"})
    assert not [c for c in db.comments.docs if c["id"] == "c1"]
    assert db.posts.docs[0]["comment_count"] == 1


def test_removing_a_chat_message_marks_it_removed_by_moderation(world):
    db, client = world
    open_report(db, "grove_message", "gm1", "u2")
    as_user("admin")
    client.post("/api/admin/reports/r1/resolve", json={"action": "remove_content"})
    msg = next(m for m in db.grove_messages.docs if m["id"] == "gm1")
    assert msg["is_deleted"] is True and msg["deleted_by"] == "moderation" and msg["deleted_at"]


def test_removing_a_swap_message_deletes_it(world):
    db, client = world
    open_report(db, "swap_message", "sm1", "u2")
    as_user("admin")
    client.post("/api/admin/reports/r1/resolve", json={"action": "remove_content"})
    assert not db.swap_messages.docs


def test_a_person_report_cannot_remove_content_only_dismiss_or_suspend(world):
    db, client = world
    open_report(db, "user", "u2", "u2")
    as_user("admin")
    assert client.post("/api/admin/reports/r1/resolve", json={"action": "remove_content"}).status_code == 400
    assert db.reports.docs[0]["status"] == "open"


def test_suspending_a_person_ends_their_sessions_and_blocks_sign_in(world):
    db, client = world
    open_report(db)
    as_user("admin")
    assert client.post("/api/admin/reports/r1/resolve", json={"action": "suspend_user"}).status_code == 200
    sam = next(u for u in db.users.docs if u["id"] == "u2")
    assert sam["suspended"] is True and sam["token_version"] == 1
    server.app.dependency_overrides.pop(server.get_current_user, None)
    res = client.post("/api/auth/login", json={"email": "u2@x.com", "password": PASSWORD})
    assert res.status_code == 403 and "suspended" in res.text.lower()


def test_a_suspended_person_with_an_old_token_is_refused_everywhere(world):
    db, client = world
    token = auth.create_access_token("u2", "u2@x.com", 0)
    next(u for u in db.users.docs if u["id"] == "u2")["suspended"] = True
    server.app.dependency_overrides.pop(server.get_current_user, None)
    res = client.get("/api/users/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 403 and "suspended" in res.text.lower()


def test_an_admin_cannot_suspend_themselves_or_another_admin(world):
    db, client = world
    open_report(db, "user", "admin", "admin")
    as_user("admin")
    assert client.post("/api/admin/reports/r1/resolve", json={"action": "suspend_user"}).status_code == 400
    assert not next(u for u in db.users.docs if u["id"] == "admin").get("suspended")


def test_every_decision_is_recorded_and_a_report_is_resolved_only_once(world):
    db, client = world
    open_report(db)
    as_user("admin")
    client.post("/api/admin/reports/r1/resolve", json={"action": "remove_content", "note": "Harassment."})
    audit = db.admin_audit.docs[-1]
    assert audit["action"] == "resolve_report" and audit["actor_id"] == "admin" and audit["target_id"] == "u2"
    assert audit["after"]["action"] == "remove_content"
    assert client.post("/api/admin/reports/r1/resolve", json={"action": "dismiss"}).status_code == 409
    assert client.post("/api/admin/reports/nope/resolve", json={"action": "dismiss"}).status_code == 404
    assert client.post("/api/admin/reports/r1/resolve", json={"action": "explode"}).status_code == 422


def test_deleting_an_account_clears_its_blocks_and_the_reports_it_filed_or_was_named_in(world, monkeypatch):
    db, client = world
    for name in ("check_ins", "user_missions", "wishlist_items", "want_list", "water_rounds", "user_badges", "photo_validations",
                 "portfolio_items", "experiment_events", "ai_usage", "email_tokens", "password_reset_tokens", "files",
                 "bouquet_flowers", "bouquet_care_logs", "waitlist", "rooms", "goals", "care_logs"):
        if not hasattr(db, name):
            setattr(db, name, Collection())

    async def no_files(user_id):
        return None

    monkeypatch.setattr(server, "delete_user_files", no_files)
    monkeypatch.setattr(server.auth_flow, "send_account_deleted_email", lambda to: "skipped")
    db.blocks.docs.extend([
        {"id": "b1", "user_id": "u1", "blocked_id": "u2"},      # u1 blocked someone
        {"id": "b2", "user_id": "u3", "blocked_id": "u1"},      # someone blocked u1
        {"id": "b3", "user_id": "u3", "blocked_id": "u2"},      # nothing to do with u1
    ])
    open_report(db, rid="by-u1", target_user="u2", target_id="post2")                     # filed by u1
    open_report(db, rid="about-u1", target_user="u1", target_id="post1", reporter_id="u3")
    open_report(db, rid="other", target_user="u3", target_id="post3", reporter_id="u2")
    res = client.post("/api/users/me/delete", json={"current_password": PASSWORD})
    assert res.status_code == 200
    assert [b["id"] for b in db.blocks.docs] == ["b3"]
    assert [r["id"] for r in db.reports.docs] == ["other"]


def test_swap_deck_cards_carry_the_owners_id_so_the_person_can_be_reported_or_blocked(world):
    _, client = world
    cards = {c["plant_id"]: c for c in client.get("/api/swap/deck").json()["cards"]}
    assert cards["pb"]["owner_id"] == "u2" and cards["pc"]["owner_id"] == "u3"
