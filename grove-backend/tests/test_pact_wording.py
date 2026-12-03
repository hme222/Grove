"""Signing the community pact is a promise, not an identity check, so the badge and the swap rules don't say "Verified"."""
import asyncio
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
import badge_catalog  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402


def test_the_catalog_names_the_pact_badge_for_what_it_is():
    badge = next(b for b in badge_catalog.BADGE_CATALOG if b["slug"] == "verified_user")
    assert badge["name"] == "Pact signed"
    assert "verif" not in badge["description"].lower()


def test_the_lazily_seeded_pact_badge_has_the_same_name(monkeypatch):
    db = FakeDb()
    db.badges = Collection()
    monkeypatch.setattr(server, "db", db)
    badge = asyncio.run(server._ensure_verified_badge())
    assert badge["name"] == "Pact signed"
    assert "verif" not in badge["description"].lower()


def test_the_swap_rules_ask_for_the_pact_not_for_verification():
    result = server._swap_eligibility({"created_at": "2020-01-01T00:00:00+00:00", "pro_active": True, "is_verified": False})
    assert result["missing"] == ["verified"]
    assert not any("verif" in r.lower() for r in result["reasons"])
    assert any("pact" in r.lower() for r in result["reasons"])
