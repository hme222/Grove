"""Throttling: sign-in guessing, signup floods, reset-mail spam and waitlist spam get a 429 and a wait time."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import auth_flow  # noqa: E402
import rate_limit  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402


# ---------- the counter ----------

def test_the_limiter_allows_up_to_the_limit_then_says_how_long_to_wait():
    lim = rate_limit.Limiter()
    for _ in range(3):
        assert lim.hit("k", 3, 60, now=0) is None
    assert lim.hit("k", 3, 60, now=10) == 50


def test_the_window_slides_so_old_tries_stop_counting():
    lim = rate_limit.Limiter()
    for _ in range(3):
        lim.hit("k", 3, 60, now=0)
    assert lim.hit("k", 3, 60, now=61) is None


def test_different_keys_are_counted_apart():
    lim = rate_limit.Limiter()
    for _ in range(3):
        lim.hit("a", 3, 60, now=0)
    assert lim.hit("a", 3, 60, now=1) is not None
    assert lim.hit("b", 3, 60, now=1) is None


def test_a_blocked_try_does_not_extend_the_wait():
    lim = rate_limit.Limiter()
    for _ in range(3):
        lim.hit("k", 3, 60, now=0)
    for t in range(1, 30):
        lim.hit("k", 3, 60, now=t)  # hammering while blocked
    assert lim.hit("k", 3, 60, now=61) is None


# ---------- the endpoints ----------

@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    db.waitlist = Collection()
    db.password_reset_tokens = Collection()
    db.users.docs.append({"id": "u1", "email": "a@b.co", "password_hash": server.hash_password("rightpass1")})
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(auth_flow, "send_password_reset_email", lambda to, link: "sent")
    return TestClient(server.app)


def login(client, email="a@b.co", password="wrongpass1", headers=None):
    return client.post("/api/auth/login", json={"email": email, "password": password}, headers=headers or {})


def test_too_many_tries_on_one_email_get_a_429_with_a_wait_time(world):
    for _ in range(rate_limit.LOGIN_EMAIL[0]):
        assert login(world).status_code == 401
    res = login(world)
    assert res.status_code == 429
    assert res.json()["detail"]["code"] == "rate_limited"
    assert int(res.headers["retry-after"]) > 0


def test_the_right_password_is_also_refused_while_the_email_is_locked(world):
    for _ in range(rate_limit.LOGIN_EMAIL[0]):
        login(world)
    assert login(world, password="rightpass1").status_code == 429


def test_another_email_is_not_locked_by_the_first(world):
    for _ in range(rate_limit.LOGIN_EMAIL[0] + 1):
        login(world)
    assert login(world, email="other@b.co").status_code == 401


def test_the_email_is_counted_without_regard_to_case_or_spaces(world):
    for i in range(rate_limit.LOGIN_EMAIL[0]):
        login(world, email=" A@B.co " if i % 2 else "a@b.co")
    assert login(world, email="A@b.CO").status_code == 429


def test_one_address_trying_many_emails_is_stopped_by_the_ip_limit(world):
    for i in range(rate_limit.LOGIN_IP[0]):
        assert login(world, email=f"user{i}@b.co").status_code == 401
    assert login(world, email="one-more@b.co").status_code == 429


def test_the_ip_is_the_last_forwarded_address_so_a_spoofed_first_one_changes_nothing(world):
    for i in range(rate_limit.LOGIN_IP[0]):
        login(world, email=f"user{i}@b.co", headers={"X-Forwarded-For": f"9.9.9.{i}, 5.5.5.5"})
    assert login(world, email="late@b.co", headers={"X-Forwarded-For": "1.2.3.4, 5.5.5.5"}).status_code == 429
    assert login(world, email="late@b.co", headers={"X-Forwarded-For": "1.2.3.4, 6.6.6.6"}).status_code == 401


def test_reset_mail_requests_are_limited_per_ip(world):
    for i in range(rate_limit.FORGOT_IP[0]):
        assert world.post("/api/auth/password/forgot", json={"email": f"x{i}@b.co"}).status_code == 200
    assert world.post("/api/auth/password/forgot", json={"email": "x@b.co"}).status_code == 429


def test_reset_attempts_are_limited_per_ip(world):
    for _ in range(rate_limit.RESET_IP[0]):
        assert world.post("/api/auth/password/reset", json={"token": "nope", "password": "newpass123"}).status_code == 400
    assert world.post("/api/auth/password/reset", json={"token": "nope", "password": "newpass123"}).status_code == 429


def test_signups_are_limited_per_ip(world):
    for _ in range(rate_limit.REGISTER_IP[0]):
        assert world.post("/api/auth/register", json={}).status_code == 422  # refused for the empty body
    assert world.post("/api/auth/register", json={}).status_code == 429


def test_refresh_is_limited_per_ip(world):
    for _ in range(rate_limit.REFRESH_IP[0]):
        assert world.post("/api/auth/refresh", json={"refresh_token": "junk"}).status_code == 401
    assert world.post("/api/auth/refresh", json={"refresh_token": "junk"}).status_code == 429


def test_waitlist_joins_are_limited_per_ip(world):
    for i in range(rate_limit.WAITLIST_IP[0]):
        assert world.post("/api/waitlist", json={"email": f"w{i}@b.co"}).status_code == 200
    assert world.post("/api/waitlist", json={"email": "late@b.co"}).status_code == 429
