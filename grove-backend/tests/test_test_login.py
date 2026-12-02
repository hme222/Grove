"""The credential-free test sign-in is off by default and can never be switched on in production."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

from fakes import FakeDb  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    db = FakeDb()
    monkeypatch.setattr(server, "db", db)
    monkeypatch.delenv("ENABLE_TEST_LOGIN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    return TestClient(server.app)


def test_the_route_does_not_exist_unless_the_flag_is_set(client):
    assert client.post("/api/auth/test-login").status_code == 404


def test_the_flag_alone_is_not_enough_in_production(client, monkeypatch):
    monkeypatch.setenv("ENABLE_TEST_LOGIN", "1")
    monkeypatch.setenv("APP_ENV", "production")
    assert client.post("/api/auth/test-login").status_code == 404
    assert server.db.users.docs == []


def test_the_production_check_ignores_case_and_spaces(client, monkeypatch):
    monkeypatch.setenv("ENABLE_TEST_LOGIN", "1")
    monkeypatch.setenv("APP_ENV", " Production ")
    assert client.post("/api/auth/test-login").status_code == 404
