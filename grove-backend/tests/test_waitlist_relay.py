"""The landing page sends signups through its own small server function. The backend sees that function's address, not the
visitor's, so it trusts a visitor address only when the request carries the shared secret. Without the secret the
header is ignored and the normal per-address limit applies."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import rate_limit  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402

SECRET = "landing-secret-for-tests-0123456789"
LIMIT = rate_limit.WAITLIST_IP[0]


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    db.waitlist = Collection()
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setenv("LANDING_SHARED_SECRET", SECRET)
    return db, TestClient(server.app)


def join(client, n, visitor=None, secret=SECRET, source=None):
    headers = {}
    if secret is not None:
        headers["X-Landing-Key"] = secret
    if visitor:
        headers["X-Visitor-IP"] = visitor
    body = {"email": f"w{n}@b.co"}
    if source:
        body["source"] = source
    return client.post("/api/waitlist", json=body, headers=headers)


def test_each_visitor_gets_their_own_limit_when_the_relay_vouches_for_them(world):
    _, client = world
    assert all(join(client, i, visitor="9.9.9.1").status_code == 200 for i in range(LIMIT))
    assert join(client, 99, visitor="9.9.9.1").status_code == 429
    assert join(client, 100, visitor="9.9.9.2").status_code == 200  # a different visitor is not held back


def test_a_wrong_secret_is_ignored_so_the_visitor_header_cannot_be_used_to_dodge_the_limit(world):
    _, client = world
    assert all(join(client, i, visitor=f"8.8.8.{i}", secret="wrong").status_code == 200 for i in range(LIMIT))
    assert join(client, 99, visitor="8.8.8.200", secret="wrong").status_code == 429  # all counted as one caller


def test_no_secret_header_means_the_visitor_header_is_ignored(world):
    _, client = world
    assert all(join(client, i, visitor=f"7.7.7.{i}", secret=None).status_code == 200 for i in range(LIMIT))
    assert join(client, 99, visitor="7.7.7.200", secret=None).status_code == 429


def test_with_no_secret_configured_the_visitor_header_is_never_trusted(world, monkeypatch):
    _, client = world
    monkeypatch.delenv("LANDING_SHARED_SECRET")
    assert all(join(client, i, visitor=f"6.6.6.{i}", secret="").status_code == 200 for i in range(LIMIT))
    assert join(client, 99, visitor="6.6.6.200", secret="").status_code == 429


def test_the_landing_source_is_stored(world):
    db, client = world
    assert join(client, 1, visitor="9.9.9.1", source="landing").status_code == 200
    assert db.waitlist.docs[0]["source"] == "landing"


def test_a_missing_visitor_address_falls_back_to_the_connecting_address(world):
    _, client = world
    assert all(join(client, i).status_code == 200 for i in range(LIMIT))
    assert join(client, 99).status_code == 429
