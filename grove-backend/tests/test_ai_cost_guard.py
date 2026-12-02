"""Every endpoint that calls a model checks the fair-use caps first, and counts the call it makes."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import entitlements  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402

OWN_PATH = "grove-app/uploads/u1/own.png"

# (method, url, json body, the model function in server.py the endpoint calls)
MODEL_ENDPOINTS = [
    ("post", "/api/plants/p1/ai-schedule", None, "suggest_watering_schedule"),
    ("post", "/api/plants/p1/generate-biography", None, "generate_plant_biography"),
    ("post", "/api/users/me/generate-personality", None, "generate_plant_personality"),
    ("post", "/api/bouquets/b1/identify-text", None, "call_claude"),
    ("get", "/api/bouquets/b1/care-plan", None, "call_claude"),
    ("post", "/api/plants/validate-photo", {"path": OWN_PATH}, "call_claude_vision"),
]


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    for name in ("bouquets", "bouquet_flowers", "files", "photo_validations"):
        setattr(db, name, Collection())
    db.users.docs.append({"id": "u1"})
    db.plants.docs.append({"id": "p1", "user_id": "u1", "common_name": "Pothos", "photos": []})
    db.bouquets.docs.append({"id": "b1", "user_id": "u1", "name": "Tulips", "notes": "pink tulips"})
    db.bouquet_flowers.docs.append({"id": "f1", "bouquet_id": "b1", "common_name": "Tulip", "vase_life_days": 5})
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(server, "get_object", lambda path: (b"\x89PNG\r\n\x1a\n" + b"\x00" * 16, "image/png"))
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    yield db
    server.app.dependency_overrides.pop(server.get_current_user, None)


def call(client, method, url, body):
    return client.request(method.upper(), url, json=body) if body else client.request(method.upper(), url)


@pytest.mark.parametrize("method,url,body,model_fn", MODEL_ENDPOINTS)
def test_an_account_over_its_cap_gets_a_429_and_no_model_call(world, monkeypatch, method, url, body, model_fn):
    calls = []

    async def over(db, user_id, now=None):
        return "fair_use_burst"

    async def model(*a, **k):
        calls.append(1)
        return "{}"

    monkeypatch.setattr(entitlements, "over_cap", over)
    monkeypatch.setattr(server, model_fn, model)
    res = call(TestClient(server.app), method, url, body)
    assert res.status_code == 429
    assert res.json()["detail"]["code"] == "fair_use_burst"
    assert calls == []


def test_a_biography_is_counted_against_the_cap(world, monkeypatch):
    async def bio(data):
        return "A calm, trailing plant."

    monkeypatch.setattr(server, "generate_plant_biography", bio)
    res = TestClient(server.app).post("/api/plants/p1/generate-biography")
    assert res.status_code == 200
    assert [d["kind"] for d in world.ai_usage.docs] == ["biography"]


def test_a_care_plan_is_counted_but_a_saved_one_is_not(world, monkeypatch):
    async def model(system, prompt):
        return '{"vase_life_days": 5, "immediate_steps": [], "daily_steps": [], "day_specific": [], "preserve_note": ""}'

    monkeypatch.setattr(server, "call_claude", model)
    client = TestClient(server.app)
    assert client.get("/api/bouquets/b1/care-plan").status_code == 200
    assert len(world.ai_usage.docs) == 1
    assert client.get("/api/bouquets/b1/care-plan").status_code == 200  # served from the saved plan
    assert len(world.ai_usage.docs) == 1
