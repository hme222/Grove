"""Seeded demo accounts are not admins by default, never in production, and rotating their password ends their sessions."""
import importlib
import os
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "scripts"))

seed_testing = pytest.importorskip("seed_testing", reason="seed dependencies are not installed")
rotate = pytest.importorskip("rotate_test_accounts", reason="script dependencies are not installed")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("SEED_ADMINS", raising=False)


def test_only_the_demo_panel_account_is_an_admin_by_default():
    assert seed_testing.admin_flag("groveling") is True
    for name in ("mayagreens", "rootsandstems", "clarenolan_studio"):
        assert seed_testing.admin_flag(name) is False


def test_nobody_is_seeded_as_an_admin_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SEED_ADMINS", "groveling")
    assert seed_testing.admin_flag("groveling") is False


def test_the_admin_list_can_be_set_or_emptied(monkeypatch):
    monkeypatch.setenv("SEED_ADMINS", "mayagreens, groveling")
    assert seed_testing.admin_flag("mayagreens") is True
    monkeypatch.setenv("SEED_ADMINS", "")
    assert seed_testing.admin_flag("groveling") is False


def test_rotating_a_password_also_raises_the_session_version():
    update = rotate.build_update({"id": "u1", "username": "mayagreens", "is_admin": False}, "HASH", revoke_admin=False, keep=set())
    assert update == {"$set": {"password_hash": "HASH"}, "$inc": {"token_version": 1}}


def test_revoking_admin_drops_it_except_for_the_keep_list():
    admin = {"id": "u1", "username": "mayagreens", "is_admin": True}
    kept = {"id": "u2", "username": "groveling", "is_admin": True}
    assert rotate.build_update(admin, "H", revoke_admin=True, keep={"groveling"})["$set"]["is_admin"] is False
    assert "is_admin" not in rotate.build_update(kept, "H", revoke_admin=True, keep={"groveling"})["$set"]
