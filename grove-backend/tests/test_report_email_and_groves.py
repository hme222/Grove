"""A new report emails support (so it is seen without anyone checking a queue), and a whole grove can be reported and,
if an admin removes it, disappears for everyone."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")

import auth_flow  # noqa: E402
from test_blocking_reporting import as_user, ids, open_report, report, world  # noqa: E402,F401


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(server.auth_flow, "send_report_notice_email", lambda r: calls.append(dict(r)) or "sent")
    return calls


# ---------- the email to support ----------

def test_a_new_report_sends_one_email_with_what_support_needs(world, sent):
    db, client = world
    assert report(client, "post", "post2", details="Rude.").status_code == 200
    assert len(sent) == 1
    r = sent[0]
    assert r["target_type"] == "post" and r["reason"] == "harassment" and r["details"] == "Rude."
    assert "rude words" in r["snapshot"] and r["id"] == db.reports.docs[0]["id"]


def test_reporting_the_same_thing_again_does_not_send_a_second_email(world, sent):
    _, client = world
    report(client, "post", "post2")
    report(client, "post", "post2", reason="spam")
    assert len(sent) == 1


def test_a_refused_report_sends_nothing(world, sent):
    _, client = world
    assert report(client, "post", "post1").status_code == 400
    assert report(client, "post", "nope").status_code == 404
    assert report(client, "post", "post2", reason="because").status_code == 422
    assert sent == []


def test_a_broken_mail_server_never_stops_a_report(world, monkeypatch):
    db, client = world

    def broken(r):
        raise RuntimeError("smtp down")

    monkeypatch.setattr(server.auth_flow, "send_report_notice_email", broken)
    assert report(client, "post", "post2").status_code == 200
    assert len(db.reports.docs) == 1


def test_the_email_goes_to_support_with_the_reason_in_the_subject_and_no_users_addresses_or_links(monkeypatch):
    monkeypatch.delenv("MODERATION_EMAIL_TO", raising=False)
    r = {"id": "r1", "target_type": "post", "target_id": "post2", "target_user_id": "u2", "reporter_id": "u1",
         "reason": "harassment", "details": "Keeps replying to me.", "snapshot": "from sam, rude words here"}
    msg = auth_flow._report_notice_message(r)
    body = msg.get_content()
    assert msg["To"] == "support@floragrove.app"
    assert msg["Subject"] == "FloraGrove report: harassment (post)"
    for needle in ("Keeps replying to me.", "from sam, rude words here", "r1", "post2", "u2"):
        assert needle in body
    assert "http" not in body.lower() and "@x.com" not in body


def test_the_recipient_can_be_changed_by_setting(monkeypatch):
    monkeypatch.setenv("MODERATION_EMAIL_TO", "safety@floragrove.app")
    msg = auth_flow._report_notice_message({"id": "r", "target_type": "user", "target_id": "u", "target_user_id": "u",
                                            "reporter_id": "x", "reason": "spam", "details": "", "snapshot": ""})
    assert msg["To"] == "safety@floragrove.app"


def test_with_no_sender_configured_it_is_skipped_and_the_words_are_not_logged(monkeypatch, caplog):
    monkeypatch.delenv("EMAIL_SMTP_HOST", raising=False)
    caplog.set_level("INFO")
    r = {"id": "r1", "target_type": "post", "target_id": "p", "target_user_id": "u2", "reporter_id": "u1",
         "reason": "spam", "details": "secret details", "snapshot": "secret words"}
    assert auth_flow.send_report_notice_email(r) == "skipped"
    assert "secret" not in caplog.text


def test_with_a_sender_configured_it_is_sent(monkeypatch):
    monkeypatch.setenv("EMAIL_SMTP_HOST", "smtp.example.test")
    calls = []
    monkeypatch.setattr(auth_flow, "_smtp_send", lambda host, msg: calls.append((host, msg["To"])))
    r = {"id": "r", "target_type": "post", "target_id": "p", "target_user_id": "u", "reporter_id": "x", "reason": "spam", "details": "", "snapshot": ""}
    assert auth_flow.send_report_notice_email(r) == "sent"
    assert calls == [("smtp.example.test", "support@floragrove.app")]


# ---------- reporting a whole grove ----------

def test_a_grove_can_be_reported_by_someone_who_can_see_it_and_not_by_its_creator(world):
    db, client = world
    as_user("u2")
    res = report(client, "grove", "g1", reason="inappropriate")
    assert res.status_code == 200 and res.json()["user_id"] == "u1"      # the creator, so they can be blocked
    assert "Ferns" in db.reports.docs[0]["snapshot"]
    as_user("u1")
    assert report(client, "grove", "g1").status_code == 400


def test_a_private_grove_you_are_not_in_cannot_be_reported_and_looks_like_it_does_not_exist(world):
    db, client = world
    db.groves.docs.append({"id": "gp", "name": "Secret", "is_private": True, "created_by": "u3"})
    assert report(client, "grove", "gp").status_code == 404
    assert report(client, "grove", "nope").status_code == 404


def test_removing_a_reported_grove_hides_it_for_everyone_but_keeps_peoples_own_posts(world):
    db, client = world
    open_report(db, "grove", "g1", "u1")
    as_user("admin")
    assert client.post("/api/admin/reports/r1/resolve", json={"action": "remove_content"}).status_code == 200
    grove = db.groves.docs[0]
    assert grove["removed_by_moderation"] is True and grove["removed_at"]
    for uid in ("u1", "u2"):
        as_user(uid)
        assert client.get("/api/groves/g1").status_code == 404
        assert client.get("/api/groves/g1/members").status_code == 404
        assert client.get("/api/groves/g1/feed").status_code == 404
        assert client.get("/api/groves/g1/messages").status_code == 404
        assert client.post("/api/groves/g1/join").status_code == 404
        assert "g1" not in ids(client.get("/api/groves").json())
        assert "g1" not in ids(client.get("/api/groves/discover").json())
    assert any(p["id"] == "post2" for p in db.posts.docs)   # members' posts are theirs and stay


def test_a_grove_report_can_also_be_dismissed_or_its_creator_suspended(world):
    db, client = world
    open_report(db, "grove", "g1", "u1", rid="r1")
    open_report(db, "grove", "g1", "u1", rid="r2")
    as_user("admin")
    assert client.post("/api/admin/reports/r1/resolve", json={"action": "dismiss"}).status_code == 200
    assert not db.groves.docs[0].get("removed_by_moderation")
    assert client.post("/api/admin/reports/r2/resolve", json={"action": "suspend_user"}).status_code == 200
    assert next(u for u in db.users.docs if u["id"] == "u1")["suspended"] is True
