"""Swaps and groves hold their own rules on the server: other people's records come back with public fields only,
swap steps need the same eligibility the app shows, and a private grove can be joined only with an invite."""
import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

from fakes import Collection, FakeDb  # noqa: E402

OLD = (datetime.now(timezone.utc) - timedelta(days=200)).isoformat()
FUTURE = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
PRIVATE_FIELDS = ("email", "verification_phone", "location_postcode", "sso_google_sub", "is_admin", "token_version",
                  "password_reset_sent_at", "hardiness_zone")


def eligible_user(uid, **kw):
    return {"id": uid, "username": uid, "display_name": uid.title(), "email": f"{uid}@x.com", "created_at": OLD,
            "pro_active": True, "is_verified": True, "verification_phone": "555-0100", "location_postcode": "97201",
            "sso_google_sub": "g-123", "is_admin": False, "token_version": 3, "hardiness_zone": "8b",
            "verified_user": True, "avatar_url": "", **kw}


@pytest.fixture
def world(monkeypatch):
    db = FakeDb()
    for name in ("swaps", "swap_interests", "swap_messages", "swap_passes", "notifications", "groves",
                 "grove_members", "grove_invites"):
        setattr(db, name, Collection())
    db.users.docs.extend([eligible_user("u1"), eligible_user("u2")])
    monkeypatch.setattr(server, "db", db)

    async def nothing(*a, **k):
        return None

    for name in ("check_and_award_badges", "create_notification"):
        monkeypatch.setattr(server, name, nothing)
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": "u1", "email": "a@b.c"}
    yield db, TestClient(server.app)
    server.app.dependency_overrides.pop(server.get_current_user, None)


def as_user(uid):
    server.app.dependency_overrides[server.get_current_user] = lambda: {"user_id": uid, "email": f"{uid}@x.com"}


def add_swap(db, status="matched"):
    db.plants.docs.extend([
        {"id": "pa", "user_id": "u1", "common_name": "Pothos", "photo_url": "x/u1.png", "notes": "private note", "room": "Kitchen",
         "photos": [{"path": "x"}], "offered_for_swap": True},
        {"id": "pb", "user_id": "u2", "common_name": "Fern", "latin_name": "Nephrolepis", "nickname": "Fernie",
         "photo_url": "x/u2.png", "notes": "their private note", "room": "Bedroom", "photos": [{"path": "y"}], "offered_for_swap": True},
    ])
    db.swaps.docs.append({"id": "s1", "user_a": "u1", "user_b": "u2", "plant_a": "pa", "plant_b": "pb", "status": status,
                          "created_at": "2026-01-01", "updated_at": "2026-01-01"})


def assert_public(user):
    assert user and user["id"] and user["username"]
    for f in PRIVATE_FIELDS:
        assert f not in user, f"{f} leaked"
    assert "password_hash" not in user


# ---------- other people's records ----------

def test_a_match_shows_the_other_person_with_public_fields_only(world):
    db, client = world
    add_swap(db)
    [m] = client.get("/api/swaps/matches").json()["matches"]
    assert_public(m["other_user"])
    their = m["their_plant"]
    assert set(their) <= {"id", "common_name", "latin_name", "nickname", "photo_url"}
    assert "notes" not in their and "room" not in their and "photos" not in their


def test_swap_detail_shows_the_other_person_with_public_fields_only(world):
    db, client = world
    add_swap(db)
    assert_public(client.get("/api/swaps/s1").json()["other_user"])


def test_received_interests_show_the_asker_with_public_fields_only(world):
    db, client = world
    add_swap(db)
    db.swap_interests.docs.append({"id": "i1", "user_id": "u2", "owner_id": "u1", "plant_id": "pa", "status": "pending",
                                   "created_at": "2026-01-01"})
    [i] = client.get("/api/swaps/interests/received").json()["interests"]
    assert_public(i["user"])


# ---------- eligibility on the server ----------

def test_a_new_free_unverified_account_cannot_express_interest(world):
    db, client = world
    add_swap(db)
    db.users.docs[0].update(created_at=datetime.now(timezone.utc).isoformat(), pro_active=False, is_verified=False)
    res = client.post("/api/swaps/interest", json={"plant_id": "pb"})
    assert res.status_code == 403
    assert db.swap_interests.docs == []


def test_an_ineligible_account_cannot_message_or_confirm_a_swap(world):
    db, client = world
    add_swap(db, status="messaging")
    db.users.docs[0].update(is_verified=False)
    assert client.post("/api/swaps/s1/messages", json={"body": "hi"}).status_code == 403
    assert client.post("/api/swaps/s1/confirm").status_code == 403


def test_the_refusal_names_what_is_missing(world):
    db, client = world
    add_swap(db)
    db.users.docs[0].update(is_verified=False)
    detail = client.post("/api/swaps/interest", json={"plant_id": "pb"}).json()["detail"]
    assert "pact" in " ".join(detail["reasons"]).lower()
    assert "verified" in detail["missing"]


def test_an_eligible_account_can_express_interest_in_a_listed_plant(world):
    db, client = world
    add_swap(db)
    db.swaps.docs.clear()
    assert client.post("/api/swaps/interest", json={"plant_id": "pb"}).status_code == 200


def test_interest_in_a_plant_that_is_not_listed_is_not_found(world):
    db, client = world
    add_swap(db)
    db.plants.docs[1]["offered_for_swap"] = False
    assert client.post("/api/swaps/interest", json={"plant_id": "pb"}).status_code == 404


def test_pro_by_a_grant_counts_as_pro_for_swaps(world):
    db, client = world
    add_swap(db)
    db.swaps.docs.clear()
    db.users.docs[0].update(pro_active=False, tier="free", pro_until=FUTURE, pro_source="founder")
    assert client.post("/api/swaps/interest", json={"plant_id": "pb"}).status_code == 200


# ---------- private groves ----------

def add_grove(db, private=True):
    db.groves.docs.append({"id": "g1", "name": "Secret", "is_private": private, "created_by": "u2"})
    db.grove_members.docs.append({"id": "m2", "grove_id": "g1", "user_id": "u2", "role": "admin"})


def test_a_private_grove_cannot_be_joined_without_an_invite(world):
    db, client = world
    add_grove(db)
    assert client.post("/api/groves/g1/join").status_code == 404
    assert client.post("/api/groves/g1/join", json={"invite_code": "guess"}).status_code == 404
    assert not [m for m in db.grove_members.docs if m["user_id"] == "u1"]


def test_a_private_grove_hides_itself_from_non_members(world):
    db, client = world
    add_grove(db)
    assert client.get("/api/groves/g1").status_code == 404


def test_an_admin_makes_an_invite_and_it_lets_one_person_in_once(world):
    db, client = world
    add_grove(db)
    as_user("u2")
    code = client.post("/api/groves/g1/invites").json()["invite_code"]
    assert code and code not in str(db.grove_invites.docs)  # only a hash is kept
    as_user("u1")
    assert client.post("/api/groves/g1/join", json={"invite_code": code}).status_code == 200
    assert any(m["user_id"] == "u1" for m in db.grove_members.docs)
    db.users.docs.append(eligible_user("u3"))
    as_user("u3")
    assert client.post("/api/groves/g1/join", json={"invite_code": code}).status_code == 404  # used


def test_an_expired_invite_does_not_work(world):
    db, client = world
    add_grove(db)
    as_user("u2")
    code = client.post("/api/groves/g1/invites").json()["invite_code"]
    db.grove_invites.docs[0]["expires_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    as_user("u1")
    assert client.post("/api/groves/g1/join", json={"invite_code": code}).status_code == 404


def test_an_invite_for_one_grove_does_not_open_another(world):
    db, client = world
    add_grove(db)
    db.groves.docs.append({"id": "g2", "name": "Other", "is_private": True, "created_by": "u2"})
    db.grove_members.docs.append({"id": "m3", "grove_id": "g2", "user_id": "u2", "role": "admin"})
    as_user("u2")
    code = client.post("/api/groves/g1/invites").json()["invite_code"]
    as_user("u1")
    assert client.post("/api/groves/g2/join", json={"invite_code": code}).status_code == 404


def test_only_an_admin_of_the_grove_can_make_an_invite(world):
    db, client = world
    add_grove(db)
    db.grove_members.docs.append({"id": "m1", "grove_id": "g1", "user_id": "u1", "role": "member"})
    assert client.post("/api/groves/g1/invites").status_code == 403
    db.users.docs.append(eligible_user("u3"))
    as_user("u3")
    assert client.post("/api/groves/g1/invites").status_code == 404  # not even a member: the grove isn't visible


def test_a_public_grove_still_joins_with_no_code(world):
    db, client = world
    add_grove(db, private=False)
    assert client.post("/api/groves/g1/join").status_code == 200
