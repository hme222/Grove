"""New passwords are checked against a short built-in list of the most common ones. Nothing is sent anywhere."""
import pytest

import server
from tests.test_input_validation import world  # noqa: F401  (same in-memory app setup)


@pytest.mark.parametrize("pw", ["password", "Password1", "12345678", "QWERTYUIOP", "iloveyou", "Letmein123"])
def test_a_common_password_is_refused_at_sign_up_with_a_plain_message(world, pw):
    _, client = world
    server.app.dependency_overrides.pop(server.get_current_user, None)
    res = client.post("/api/auth/register", json={"email": "new@x.com", "password": pw})
    assert res.status_code == 422
    assert "too common" in res.text


def test_a_common_password_is_refused_on_reset_too(world):
    _, client = world
    res = client.post("/api/auth/password/reset", json={"token": "t", "password": "password123"})
    assert res.status_code == 422
    assert "too common" in res.text


def test_an_uncommon_password_is_not_refused_for_being_common(world):
    _, client = world
    server.app.dependency_overrides.pop(server.get_current_user, None)
    res = client.post("/api/auth/register", json={"email": "fine@x.com", "password": "fern-garden-42-sun"})
    assert "too common" not in res.text


def test_signing_in_with_an_old_common_password_still_works():
    import auth
    hashed = auth.hash_password("password")  # an account made before this rule
    assert auth.verify_password("password", hashed)
