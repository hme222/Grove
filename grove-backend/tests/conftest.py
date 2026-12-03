import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import species_safety


@pytest.fixture(autouse=True)
def pet_safety_labels_on(monkeypatch):
    """Most tests cover how sourced pet-safety values are handled, so labels are on by default here.
    The held-back (link-only) mode that ships has its own tests, which switch this off."""
    monkeypatch.setattr(species_safety, "LABELS_ENABLED", True)


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    """Attempt counts are kept in memory for the life of the process; every test starts with none."""
    try:
        import rate_limit
    except ImportError:
        yield
        return
    rate_limit.reset()
    yield
    rate_limit.reset()


@pytest.fixture(autouse=True)
def fresh_ai_reservations():
    """Places held for AI calls that are on their way are kept in memory; every test starts with none."""
    import entitlements
    entitlements.reset_pending()
    yield
    entitlements.reset_pending()
