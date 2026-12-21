import httpx
import respx
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app

client = TestClient(app)
PARAMS = {"lat": -6.8915, "lng": 107.6107, "radius": 1500}


@respx.mock
def test_too_many_searches_get_429(monkeypatch):
    monkeypatch.setattr(settings, "searches_per_minute", 2)
    respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, json={"elements": []}))
    assert client.get("/api/cafes", params=PARAMS).status_code == 200
    assert client.get("/api/cafes", params=PARAMS).status_code == 200
    r = client.get("/api/cafes", params=PARAMS)
    assert r.status_code == 429
    assert "Too many searches" in r.json()["detail"]
    assert 1 <= int(r.headers["Retry-After"]) <= 60


def test_favourites_are_not_limited(monkeypatch):
    monkeypatch.setattr(settings, "searches_per_minute", 1)
    headers = {"X-Device-Id": "11111111-1111-1111-1111-111111111111"}
    for _ in range(3):
        assert client.get("/api/favourites", headers=headers).status_code == 200


@respx.mock
def test_zero_turns_the_limit_off(monkeypatch):
    monkeypatch.setattr(settings, "searches_per_minute", 0)
    respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, json={"elements": []}))
    for _ in range(5):
        assert client.get("/api/cafes", params=PARAMS).status_code == 200