"""A short filter for the words that can never be right to send to another person. It matches whole words only (so
gardening words are safe), sees through simple disguises, refuses the post with a plain message and logs the surface and
the person, never the words. It is a first line: reports and blocks handle everything it cannot."""
import json
import logging
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")

import content_filter  # noqa: E402
from test_blocking_reporting import as_user, world  # noqa: E402,F401

MESSAGE = "That has words that aren’t allowed here. Please reword it and try again."


@pytest.fixture(autouse=True)
def placeholder_terms():
    """The mechanism is tested with harmless stand-ins, so no test needs to contain a real slur."""
    content_filter.set_terms(["blorpword", "snarkle fiend", "kill yourself"])
    yield
    content_filter.set_terms(None)  # back to the shipped list


# ---------- matching ----------

@pytest.mark.parametrize("text", [
    "blorpword", "BLORPWORD", "You are a Blorpword.", "blorpwords", "x blorpword, y", "snarkle   fiend", "SNARKLE FIEND!",
    "bl0rpw0rd", "b1orpword", "blorpw0rd", "b.l.o.r.p.w.o.r.d", "b l o r p w o r d", "blörpword", "ＢＬＯＲＰＷＯＲＤ",
    "please kill yourself", "Kill-yourself",
])
def test_the_terms_are_found_in_plain_form_and_simple_disguises(text):
    assert content_filter.find_blocked(text) is True


@pytest.mark.parametrize("text", [
    "", "   ", "My monstera has a new leaf", "blorp", "snarkle", "fiend",
    "kill the aphids", "yourself", "a b c d", "I love my plant 100%", None,
])
def test_ordinary_text_and_partial_words_are_left_alone(text):
    assert content_filter.find_blocked(text) is False


def test_a_term_inside_a_longer_word_is_not_caught():
    assert content_filter.find_blocked("blorpwordsmith and unblorpword") is False


def test_the_shipped_list_loads_and_is_not_empty_and_has_the_obvious_threat():
    content_filter.set_terms(None)
    assert len(content_filter.terms()) >= 5
    assert content_filter.find_blocked("kill yourself") is True


@pytest.mark.parametrize("text", [
    "Where do I buy a garden hoe?", "The grass is brown", "Cockscomb celosia is in bloom", "My peacock plant is happy", "bass in the pond",
    "I need to assess the roots", "Classic pothos", "Scunthorpe garden club", "analysis of the soil", "cocktail tomatoes", "Maine Coon cat knocked it over",
    "fire retardant mulch", "Shrub roses", "spicy peppers", "Niger seed for finches", "chinkapin oak", "Kikuyu grass", "dyke of volcanic rock near the garden",
    "cunning plan for the fern", "bitter melon", "butt of the cutting", "balls of moss", "hell of a monstera", "damn aphids", "Pennisetum 'Fireworks'",
    "pussy willow", "assorted succulents", "Jerusalem artichoke", "sphagnum moss", "cockatoo palm", "Dutch hoe", "weed whacker", "snake plant",
])
def test_the_shipped_list_does_not_catch_plant_and_garden_words(text):
    content_filter.set_terms(None)
    assert content_filter.find_blocked(text) is False, text


# ---------- where it applies ----------

def refused(res):
    assert res.status_code == 400 and res.json()["detail"] == MESSAGE, res.text


def test_a_post_caption_with_a_blocked_word_is_refused_and_nothing_is_saved(world):
    db, client = world
    before = len(db.posts.docs)
    refused(client.post("/api/posts", json={"post_type": "plant_update", "caption": "you blorpword"}))
    assert len(db.posts.docs) == before
    assert client.post("/api/posts", json={"post_type": "plant_update", "caption": "new leaf!"}).status_code == 200


def test_a_comment_is_refused_too(world):
    db, client = world
    before = len(db.comments.docs)
    refused(client.post("/api/posts/post3/comments", json={"body": "blorpword"}))
    assert len(db.comments.docs) == before
    assert client.post("/api/posts/post3/comments", json={"body": "lovely"}).status_code == 200


def test_group_chat_messages_are_refused_when_sent_and_when_edited(world):
    db, client = world
    before = len(db.grove_messages.docs)
    refused(client.post("/api/groves/g1/messages", json={"body": "blorpword"}))
    assert len(db.grove_messages.docs) == before
    ok = client.post("/api/groves/g1/messages", json={"body": "hello all"})
    assert ok.status_code == 200
    mid = ok.json()["id"]
    refused(client.patch(f"/api/groves/g1/messages/{mid}", json={"body": "snarkle fiend"}))
    assert next(m for m in db.grove_messages.docs if m["id"] == mid)["body"] == "hello all"


def test_swap_messages_are_refused(world):
    db, client = world
    refused(client.post("/api/swaps/s1/messages", json={"body": "blorpword"}))
    assert not [m for m in db.swap_messages.docs if m["sender_id"] == "u1"]


def test_a_name_or_bio_other_people_will_read_is_refused(world):
    db, client = world
    refused(client.patch("/api/users/me", json={"display_name": "blorpword"}))
    refused(client.patch("/api/users/me", json={"bio": "I say blorpword a lot"}))
    me = next(u for u in db.users.docs if u["id"] == "u1")
    assert me["display_name"] == "U1"
    assert client.patch("/api/users/me", json={"bio": "I grow ferns"}).status_code == 200


def test_a_name_at_sign_up_is_refused_and_no_account_is_made(world):
    db, client = world
    before = len(db.users.docs)
    refused(client.post("/api/auth/register", json={"email": "new@x.com", "password": "moss-fern-71", "display_name": "blorpword"}))
    assert len(db.users.docs) == before


def test_saving_a_name_trims_it(world):
    db, client = world
    assert client.patch("/api/users/me", json={"display_name": "  Hil  "}).status_code == 200
    assert next(u for u in db.users.docs if u["id"] == "u1")["display_name"] == "Hil"


def test_a_grove_name_or_description_is_refused(world):
    db, client = world
    before = len(db.groves.docs)
    refused(client.post("/api/groves", json={"name": "blorpword club", "description": "x"}))
    refused(client.post("/api/groves", json={"name": "Fern club", "description": "for blorpword fans"}))
    assert len(db.groves.docs) == before
    assert client.post("/api/groves", json={"name": "Fern club", "description": "ferns"}).status_code == 200


def test_a_refusal_is_logged_with_where_and_who_and_never_the_words(world, caplog):
    _, client = world
    caplog.set_level(logging.INFO, logger="security")
    client.post("/api/posts/post3/comments", json={"body": "you blorpword"})
    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == "security"]
    assert any(e.get("event") == "content.refused" and e.get("surface") == "comment" and e.get("user_id") == "u1" for e in events)
    assert "blorpword" not in " ".join(r.getMessage() for r in caplog.records)
