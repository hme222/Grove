"""A server running on Render is treated as production even if APP_ENV was forgotten, and production closes the
developer conveniences: the API docs, the demo reset routes, wildcard CORS and logging login links."""
import logging
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

import env_mode  # noqa: E402

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import auth_flow  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402


class AutoDb(FakeDb):
    """Any collection the route asks for exists, empty."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        col = Collection()
        setattr(self, name, col)
        return col


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ("APP_ENV", "RENDER", "EMAIL_SMTP_HOST", "CORS_ORIGINS"):
        monkeypatch.delenv(k, raising=False)


def test_production_means_app_env_production_or_a_render_host():
    assert env_mode.is_production({"APP_ENV": "production"}) is True
    assert env_mode.is_production({"APP_ENV": " Production "}) is True
    assert env_mode.is_production({"RENDER": "true"}) is True
    assert env_mode.is_production({}) is False
    assert env_mode.is_production({"APP_ENV": "development"}) is False


def test_a_render_host_with_app_env_forgotten_still_refuses_wildcard_cors():
    with pytest.raises(RuntimeError):
        server.cors_origins({"RENDER": "true"})
    assert server.cors_origins({"RENDER": "true", "CORS_ORIGINS": "https://app.example.com"}) == ["https://app.example.com"]
    assert server.cors_origins({}) == ["*"]  # local development keeps its convenience


def test_the_api_docs_are_off_in_production_and_on_locally():
    assert server.docs_settings({"APP_ENV": "production"}) == {"docs_url": None, "redoc_url": None, "openapi_url": None}
    assert server.docs_settings({"RENDER": "true"})["openapi_url"] is None
    assert server.docs_settings({}) == {}


def test_a_login_link_is_never_logged_on_a_render_host_even_with_app_env_forgotten(monkeypatch, caplog):
    monkeypatch.setenv("RENDER", "true")
    caplog.set_level(logging.INFO)
    with pytest.raises(RuntimeError):
        auth_flow.send_confirmation_email("a@b.co", "https://x/confirm?token=SECRETTOKEN")
    with pytest.raises(RuntimeError):
        auth_flow.send_password_reset_email("a@b.co", "https://x/reset?token=SECRETTOKEN")
    assert "SECRETTOKEN" not in caplog.text


def test_locally_the_link_is_still_logged_for_a_developer(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    assert auth_flow.send_password_reset_email("a@b.co", "https://x/reset?token=DEVTOKEN") == "logged"
    assert "DEVTOKEN" in caplog.text


@pytest.fixture
def admin(monkeypatch):
    db = AutoDb()
    db.users.docs.append({"id": "u1", "username": "groveling", "is_admin": True, "token_version": 0})
    monkeypatch.setattr(server, "db", db)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    yield TestClient(server.app)
    server.app.dependency_overrides.pop(server.get_current_user, None)


def test_the_demo_routes_do_not_exist_in_production(admin, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    assert admin.get("/api/admin/demo/status").status_code == 404
    assert admin.post("/api/admin/demo/reset/groveling").status_code == 404
    assert admin.post("/api/admin/demo/quick-state", json={}).status_code == 404


def test_the_demo_routes_still_work_for_an_admin_locally(admin):
    assert admin.get("/api/admin/demo/status").status_code == 200


def test_a_seeding_failure_gives_a_fixed_message_not_the_exception_text(admin, monkeypatch):
    import builtins
    real = builtins.__import__

    def boom(name, *a, **k):
        if name == "seed_testing":
            raise ImportError("secret path /srv/grove/.env missing")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", boom)
    res = admin.post("/api/admin/demo/reset/groveling")
    assert res.status_code == 500
    assert "secret path" not in res.text and ".env" not in res.text
