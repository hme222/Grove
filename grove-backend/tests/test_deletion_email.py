"""After an account is deleted, a short, calm email goes to its address, so that someone who didn't do it finds out.
It carries no link (nothing to click or steal), and a mail failure never stops or undoes the deletion."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import auth_flow  # noqa: E402
import rate_limit  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402

PASSWORD = "moss-fern-71"


@pytest.fixture
def world(monkeypatch):
    rate_limit.reset()
    db = FakeDb()
    for name in ("check_ins", "user_missions", "notifications", "wishlist_items", "want_list", "water_rounds", "user_badges",
                 "user_unlocks", "photo_validations", "portfolio_items", "experiment_events", "ai_usage", "email_tokens",
                 "password_reset_tokens", "files", "swap_passes", "grove_messages", "kudos", "reactions", "comments", "posts",
                 "grove_members", "grove_invites", "groves", "swaps", "swap_messages", "swap_interests", "bouquets",
                 "bouquet_flowers", "bouquet_care_logs", "waitlist", "rooms", "goals", "streaks"):
        if not hasattr(db, name):
            setattr(db, name, Collection())
    db.users.docs.append({"id": "u1", "username": "maya", "email": "maya@x.com", "password_hash": auth.hash_password(PASSWORD), "token_version": 0})
    monkeypatch.setattr(server, "db", db)

    async def no_files(user_id):
        return None

    monkeypatch.setattr(server, "delete_user_files", no_files)
    sent = []
    monkeypatch.setattr(server.auth_flow, "send_account_deleted_email", lambda to: sent.append(to) or "sent")
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "maya@x.com"}
    yield db, TestClient(server.app), sent
    server.app.dependency_overrides.pop(server.get_current_user, None)


def test_the_email_goes_to_the_old_address_after_a_successful_deletion(world):
    _, client, sent = world
    assert client.post("/api/users/me/delete", json={"current_password": PASSWORD}).status_code == 200
    assert sent == ["maya@x.com"]


def test_nothing_is_sent_when_the_deletion_is_refused(world):
    db, client, sent = world
    assert client.post("/api/users/me/delete", json={"current_password": "wrong-pass-1"}).status_code == 403
    assert sent == []


def test_nothing_is_sent_when_the_deletion_fails_part_way(world, monkeypatch):
    db, client, sent = world

    async def boom(user_id):
        raise RuntimeError("storage down")

    monkeypatch.setattr(server, "delete_user_files", boom)
    assert client.post("/api/users/me/delete", json={"current_password": PASSWORD}).status_code == 502
    assert sent == []


def test_a_broken_mail_server_does_not_undo_or_fail_the_deletion(world, monkeypatch):
    db, client, _ = world

    def broken(to):
        raise RuntimeError("smtp down")

    monkeypatch.setattr(server.auth_flow, "send_account_deleted_email", broken)
    assert client.post("/api/users/me/delete", json={"current_password": PASSWORD}).status_code == 200
    assert not [u for u in db.users.docs if u["id"] == "u1"]


def test_the_message_is_short_plain_and_has_no_link(monkeypatch):
    monkeypatch.setenv("EMAIL_FROM", "FloraGrove <hello@floragrove.app>")
    msg = auth_flow._deleted_message("maya@x.com")
    body = msg.get_content()
    assert msg["To"] == "maya@x.com" and msg["Subject"] == "Your FloraGrove account was deleted"
    assert "http" not in body.lower() and "<a " not in body
    assert "support@floragrove.app" in body                  # where to write if it wasn't them
    assert msg["Reply-To"] == "support@floragrove.app"
    assert "wasn’t you" in body or "wasn't you" in body
    assert len(body.split()) < 120                           # short enough to read at a glance


def test_with_no_sender_configured_it_is_skipped_without_logging_the_address(monkeypatch, caplog):
    monkeypatch.delenv("EMAIL_SMTP_HOST", raising=False)
    monkeypatch.setenv("APP_ENV", "production")
    caplog.set_level("INFO")
    assert auth_flow.send_account_deleted_email("maya@x.com") == "skipped"
    assert "maya@x.com" not in caplog.text


def test_with_a_sender_configured_it_is_sent(monkeypatch):
    monkeypatch.setenv("EMAIL_SMTP_HOST", "smtp.example.test")
    calls = []
    monkeypatch.setattr(auth_flow, "_smtp_send", lambda host, msg: calls.append((host, msg["To"])))
    assert auth_flow.send_account_deleted_email("maya@x.com") == "sent"
    assert calls == [("smtp.example.test", "maya@x.com")]
