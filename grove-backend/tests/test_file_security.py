"""Stored files: who can fetch them, and what an upload has to be before it is kept."""
import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://localhost:1")
os.environ.setdefault("DB_NAME", "test_db")
os.environ.setdefault("JWT_SECRET", "test-secret")

server = pytest.importorskip("server", reason="server dependencies are not installed")
from fastapi.testclient import TestClient  # noqa: E402

import input_limits  # noqa: E402
from fakes import Collection, FakeDb  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
OWN_PATH = "app/uploads/u1/own.png"
OTHER_PATH = "app/uploads/u2/theirs.png"
BOUQUET_PATH = "app/uploads/u2/bouquet.png"


@pytest.fixture
def stored(monkeypatch):
    """A fake db plus a fake store that records what is read and written."""
    db = FakeDb()
    db.bouquets = Collection()
    db.files = Collection()
    db.plants.docs.append({"id": "p1", "user_id": "u1", "photos": []})
    db.bouquets.docs.append({"id": "b1", "user_id": "u2", "public_slug": "abc", "photo_url": BOUQUET_PATH})
    monkeypatch.setattr(server, "db", db)
    reads, writes = [], []

    def fake_get(path):
        reads.append(path)
        return PNG, "image/png"

    def fake_put(path, data, content_type):
        writes.append({"path": path, "size": len(data), "content_type": content_type})
        return {"path": path, "size": len(data)}

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(server, "get_object", fake_get)
    monkeypatch.setattr(server, "put_object", fake_put)
    monkeypatch.setattr(server, "record_check_in", noop)
    monkeypatch.setattr(server.missions_mod, "on_photo_upload", noop)
    monkeypatch.setattr(server, "check_and_award_badges", noop)
    yield db, reads, writes
    server.app.dependency_overrides.pop(server.get_current_user, None)
    server.app.dependency_overrides.pop(server.get_optional_user, None)


def signed_in():
    # get_optional_user calls get_current_user directly, so each dependency is overridden on its own.
    me = {"user_id": "u1", "email": "a@b.c"}
    server.app.dependency_overrides[server.get_current_user] = lambda: me
    server.app.dependency_overrides[server.get_optional_user] = lambda: me


# ---------- GET /files ----------

def test_a_stored_file_is_not_served_to_someone_who_is_not_signed_in(stored):
    _, reads, _ = stored
    res = TestClient(server.app).get(f"/api/files/{OWN_PATH}")
    assert res.status_code == 401
    assert reads == []


def test_a_signed_in_person_gets_the_file_with_sniffing_turned_off(stored):
    signed_in()
    res = TestClient(server.app).get(f"/api/files/{OWN_PATH}")
    assert res.status_code == 200 and res.headers["content-type"] == "image/png"
    assert res.headers["x-content-type-options"] == "nosniff"


def test_a_shared_bouquet_photo_still_loads_for_a_visitor(stored):
    res = TestClient(server.app).get(f"/api/files/{BOUQUET_PATH}")
    assert res.status_code == 200
    assert res.headers["x-content-type-options"] == "nosniff"


def test_a_file_that_is_not_a_bouquet_photo_stays_closed_to_visitors(stored):
    res = TestClient(server.app).get(f"/api/files/{OTHER_PATH}")
    assert res.status_code == 401


# ---------- POST /plants/{id}/photos ----------

def post_photo(client, name, data, content_type):
    return client.post("/api/plants/p1/photos", files={"file": (name, data, content_type)})


def test_a_plant_photo_that_is_not_an_image_is_refused(stored):
    _, _, writes = stored
    signed_in()
    res = post_photo(TestClient(server.app), "evil.png", b"<html><script>alert(1)</script></html>", "text/html")
    assert res.status_code == 400
    assert writes == []


def test_a_plant_photo_with_a_page_extension_is_refused(stored):
    _, _, writes = stored
    signed_in()
    res = post_photo(TestClient(server.app), "evil.html", PNG, "text/html")
    assert res.status_code == 400
    assert writes == []


def test_an_empty_plant_photo_is_refused(stored):
    _, _, writes = stored
    signed_in()
    assert post_photo(TestClient(server.app), "a.png", b"", "image/png").status_code == 400
    assert writes == []


def test_an_oversized_plant_photo_is_refused(stored):
    _, _, writes = stored
    signed_in()
    big = PNG + b"\x00" * input_limits.MAX_UPLOAD_BYTES
    assert post_photo(TestClient(server.app), "a.png", big, "image/png").status_code == 400
    assert writes == []


def test_a_real_plant_photo_is_stored_with_the_type_found_in_its_bytes(stored):
    db, _, writes = stored
    signed_in()
    res = post_photo(TestClient(server.app), "a.jpeg", PNG, "text/html")
    assert res.status_code == 200
    assert writes[0]["content_type"] == "image/png"
    assert db.files.docs[0]["content_type"] == "image/png"


def test_a_file_stored_with_a_page_type_is_not_served_as_a_page(stored, monkeypatch):
    signed_in()
    monkeypatch.setattr(server, "get_object", lambda path: (b"<script>alert(1)</script>", "text/html"))
    res = TestClient(server.app).get(f"/api/files/{OWN_PATH}")
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/octet-stream"


# ---------- POST /bouquets/{id}/photo ----------

def post_bouquet_photo(client, name, data, content_type):
    return client.post("/api/bouquets/b2/photo", files={"file": (name, data, content_type)})


@pytest.fixture
def my_bouquet(stored):
    db, _, writes = stored
    db.bouquets.docs.append({"id": "b2", "user_id": "u1", "name": "Mine"})
    signed_in()
    return db, writes


def test_a_bouquet_photo_that_is_not_an_image_is_refused(my_bouquet):
    _, writes = my_bouquet
    res = post_bouquet_photo(TestClient(server.app), "x.png", b"<html></html>", "text/html")
    assert res.status_code == 400
    assert writes == []


def test_an_oversized_bouquet_photo_is_refused(my_bouquet):
    _, writes = my_bouquet
    big = PNG + b"\x00" * input_limits.MAX_UPLOAD_BYTES
    assert post_bouquet_photo(TestClient(server.app), "x.png", big, "image/png").status_code == 400
    assert writes == []


def test_a_real_bouquet_photo_is_stored_with_the_type_found_in_its_bytes(my_bouquet):
    _, writes = my_bouquet
    res = post_bouquet_photo(TestClient(server.app), "x.jpg", PNG, "text/html")
    assert res.status_code == 200
    assert writes[0]["content_type"] == "image/png"


# ---------- POST /plants/{id}/photo (the cover photo) ----------

def post_cover_photo(client, name, data, content_type):
    return client.post("/api/plants/p1/photo", files={"file": (name, data, content_type)})


def test_a_cover_photo_that_is_not_an_image_is_refused(stored):
    _, _, writes = stored
    signed_in()
    res = post_cover_photo(TestClient(server.app), "x.png", b"<html></html>", "text/html")
    assert res.status_code == 400
    assert writes == []


def test_an_oversized_cover_photo_is_refused(stored):
    _, _, writes = stored
    signed_in()
    big = PNG + b"\x00" * input_limits.MAX_UPLOAD_BYTES
    assert post_cover_photo(TestClient(server.app), "x.png", big, "image/png").status_code == 400
    assert writes == []


def test_a_real_cover_photo_is_stored_with_the_type_found_in_its_bytes(stored):
    _, _, writes = stored
    signed_in()
    res = post_cover_photo(TestClient(server.app), "x.jpg", PNG, "text/html")
    assert res.status_code == 200
    assert writes[0]["content_type"] == "image/png"
