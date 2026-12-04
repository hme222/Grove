"""The species narrative is a paid model call. A signed-out visitor never starts one, a signed-in account is held to the
same cost caps as every other model feature, only one generation per species runs at once, and every path still returns
a readable summary. The model client also gives up after a short wait instead of ten minutes."""
import asyncio
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
import ai_service  # noqa: E402
import entitlements  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402

PERF = {
    "sample": {"total_plants": 5, "cohort_one_year": 3},
    "success_rate_1y_pct": 80, "median_watering_days_healthy": 7,
    "common_problems": [{"label": "brown tips"}], "avg_days_to_first_bloom": None,
}


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    db.species = Collection()
    db.species_narratives = Collection()
    db.users.docs.append({"id": "u1", "tier": "free"})
    db.species.docs.append({"id": "s1", "common_name": "Pothos", "latin_name": "Epipremnum aureum"})
    monkeypatch.setattr(server, "db", db)
    calls = []

    async def perf(species_id, current_user):
        return PERF

    async def model(species, perf_):
        calls.append(species["id"])
        await asyncio.sleep(0)
        return "A model-written summary."

    monkeypatch.setattr(server, "get_species_performance", perf)
    monkeypatch.setattr(server.ai_service, "summarize_species_performance", model)
    entitlements.reset_pending()
    yield db, calls
    entitlements.reset_pending()


def narrative(user=None, species_id="s1"):
    return asyncio.run(server.get_species_narrative(species_id, user))


def test_a_signed_out_visitor_never_starts_a_model_call(world):
    db, calls = world
    out = narrative(user=None)
    assert calls == []
    assert out["narrative"] and "80%" in out["narrative"]  # the plain summary from the numbers


def test_a_signed_in_account_gets_the_model_summary_and_it_counts_as_a_call(world):
    db, calls = world
    out = narrative(user={"user_id": "u1"})
    assert calls == ["s1"] and out["narrative"] == "A model-written summary."
    assert [d["kind"] for d in db.ai_usage.docs] == ["species_narrative"]


def test_an_account_over_its_cap_gets_the_plain_summary_not_an_error(world, monkeypatch):
    db, calls = world

    async def over(db_, user_id, now=None):
        return "fair_use_daily"

    monkeypatch.setattr(entitlements, "over_cap", over)
    out = narrative(user={"user_id": "u1"})
    assert calls == [] and "80%" in out["narrative"]


def test_parallel_requests_for_one_species_start_one_generation(world):
    db, calls = world

    async def many():
        return await asyncio.gather(*[server.get_species_narrative("s1", {"user_id": "u1"}) for _ in range(5)])

    results = asyncio.run(many())
    assert len(calls) == 1
    assert all(r["narrative"] for r in results)


def test_a_cached_summary_is_served_to_anyone_without_a_call(world):
    db, calls = world
    db.species_narratives.docs.append({"species_id": "s1", "narrative": "Cached text.", "generated_at": "2999-01-01T00:00:00+00:00"})
    out = narrative(user=None)
    assert out["narrative"] == "Cached text." and calls == []


def test_the_model_client_gives_up_quickly_and_retries_once():
    assert ai_service.client.max_retries == 1
    t = ai_service.client.timeout
    assert getattr(t, "read", t) <= 60 and getattr(t, "connect", 0) <= 10
