import httpx
import respx
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
from app.db import Feedback, Search, SessionLocal
from app.main import app

client = TestClient(app)
ME = {"X-Device-Id": "11111111-1111-1111-1111-111111111111"}
SOMEONE_ELSE = {"X-Device-Id": "22222222-2222-2222-2222-222222222222"}


def test_save_list_and_delete_favourite():
    r = client.post("/api/favourites", json={"place_id": "node/111", "note": "good wifi"}, headers=ME)
    assert r.status_code == 201
    fav = r.json()
    assert fav["place_id"] == "node/111" and fav["note"] == "good wifi"

    assert [f["place_id"] for f in client.get("/api/favourites", headers=ME).json()] == ["node/111"]
    assert client.get("/api/favourites", headers=SOMEONE_ELSE).json() == []   # private per device

    assert client.delete(f"/api/favourites/{fav['id']}", headers=ME).status_code == 204
    assert client.get("/api/favourites", headers=ME).json() == []


def test_saving_twice_updates_the_note():
    client.post("/api/favourites", json={"place_id": "node/111", "note": "first"}, headers=ME)
    client.post("/api/favourites", json={"place_id": "node/111", "note": "second"}, headers=ME)
    favs = client.get("/api/favourites", headers=ME).json()
    assert len(favs) == 1 and favs[0]["note"] == "second"


def test_cannot_delete_someone_elses_favourite():
    fav = client.post("/api/favourites", json={"place_id": "node/111"}, headers=ME).json()
    assert client.delete(f"/api/favourites/{fav['id']}", headers=SOMEONE_ELSE).status_code == 404


def test_bad_input_is_400():
    assert client.get("/api/favourites").status_code == 400                       # no device id
    assert client.post("/api/favourites", json={"place_id": "nonsense"}, headers=ME).status_code == 400


def test_feedback_is_saved():
    r = client.post("/api/feedback", json={"place_id": "way/222", "liked": True}, headers=ME)
    assert r.status_code == 201
    with SessionLocal() as db:
        row = db.scalar(select(Feedback))
    assert row.place_id == "way/222" and row.liked is True


@respx.mock
def test_searches_are_logged():
    respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, json={"elements": []}))
    client.get("/api/cafes", params={"lat": -6.8915, "lng": 107.6107, "radius": 1500, "wifi": True})
    with SessionLocal() as db:
        row = db.scalar(select(Search))
    assert row.radius == 1500 and row.filters["wifi"] is True and row.result_count == 0