"""Security events are written to a dedicated log with who and where but never a password, a token or a full
email address, and a photo link's file token is blanked out of the access log."""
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
import security_log  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    db.admin_audit = Collection()
    db.users.docs.append({
        "id": "u1", "email": "maya@x.com", "username": "maya", "password_hash": auth.hash_password("moss-fern-71"),
        "token_version": 0, "is_admin": True, "tier": "free",
    })
    db.users.docs.append({"id": "u2", "email": "sam@x.com", "username": "sam", "token_version": 0})
    monkeypatch.setattr(server, "db", db)
    return db, TestClient(server.app)


def events(caplog):
    out = []
    for r in caplog.records:
        if r.name == "security":
            out.append(json.loads(r.getMessage()))
    return out


def test_a_failed_sign_in_is_logged_without_the_password_or_the_full_email(world, caplog):
    _, client = world
    caplog.set_level(logging.INFO, logger="security")
    client.post("/api/auth/login", json={"email": "maya@x.com", "password": "wrong-pass-1"})
    [event] = [e for e in events(caplog) if e["event"] == "auth.login.failure"]
    assert event["email"] == "m***@x.com"
    assert "ip" in event
    text = json.dumps(events(caplog))
    assert "wrong-pass-1" not in text and "maya@x.com" not in text


def test_a_good_sign_in_is_logged_with_the_account(world, caplog):
    _, client = world
    caplog.set_level(logging.INFO, logger="security")
    client.post("/api/auth/login", json={"email": "maya@x.com", "password": "moss-fern-71"})
    assert any(e["event"] == "auth.login.success" and e["user_id"] == "u1" for e in events(caplog))


def test_a_lockout_is_logged_with_the_kind_of_limit_but_not_the_email(world, caplog):
    _, client = world
    caplog.set_level(logging.INFO, logger="security")
    for _ in range(rate_limit.LOGIN_EMAIL[0] + 1):
        client.post("/api/auth/login", json={"email": "maya@x.com", "password": "wrong-pass-1"})
    locked = [e for e in events(caplog) if e["event"] == "auth.lockout"]
    assert locked and locked[0]["limit"] == "login:email"
    assert "maya@x.com" not in json.dumps(locked)


def test_a_refused_refresh_is_logged(world, caplog):
    db, client = world
    caplog.set_level(logging.INFO, logger="security")
    stale = auth.create_refresh_token("u1", 0)
    db.users.docs[0]["token_version"] = 1
    assert client.post("/api/auth/refresh", json={"refresh_token": stale}).status_code == 401
    assert any(e["event"] == "auth.refresh.rejected" and e["user_id"] == "u1" for e in events(caplog))


def test_signing_out_everywhere_is_logged(world, caplog):
    _, client = world
    caplog.set_level(logging.INFO, logger="security")
    client.post("/api/auth/logout-all", headers={"Authorization": "Bearer " + auth.create_access_token("u1", "maya@x.com", 0)})
    assert any(e["event"] == "auth.logout_all" and e["user_id"] == "u1" for e in events(caplog))


def test_an_admin_change_is_logged_and_kept_in_an_audit_record(world, caplog):
    db, client = world
    caplog.set_level(logging.INFO, logger="security")
    res = client.post("/api/admin/users/u2/verify", json={"is_verified": True},
                      headers={"Authorization": "Bearer " + auth.create_access_token("u1", "maya@x.com", 0)})
    assert res.status_code == 200
    assert any(e["event"] == "admin.verify_user" and e["actor_id"] == "u1" and e["target_id"] == "u2" for e in events(caplog))
    [record] = db.admin_audit.docs
    assert record["actor_id"] == "u1" and record["target_id"] == "u2" and record["after"]["is_verified"] is True


def test_a_refused_admin_attempt_is_logged(world, caplog):
    db, client = world
    caplog.set_level(logging.INFO, logger="security")
    res = client.post("/api/admin/users/u1/verify", json={"is_verified": True},
                      headers={"Authorization": "Bearer " + auth.create_access_token("u2", "sam@x.com", 0)})
    assert res.status_code == 403
    assert any(e["event"] == "admin.denied" and e["actor_id"] == "u2" for e in events(caplog))


def test_the_file_token_is_blanked_out_of_the_access_log():
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                               ("1.2.3.4:5", "GET", "/api/files/a/b.png?ft=eyJhbGciOi.abc.def&x=1", "1.1", 200), None)
    assert security_log.RedactFileToken().filter(record) is True
    assert "eyJhbGciOi" not in record.getMessage()
    assert "ft=[REDACTED]" in record.getMessage() and "x=1" in record.getMessage()


def test_mask_email_keeps_the_domain_and_one_letter():
    assert security_log.mask_email("maya@x.com") == "m***@x.com"
    assert security_log.mask_email("") == ""
    assert security_log.mask_email("nonsense") == "***"
