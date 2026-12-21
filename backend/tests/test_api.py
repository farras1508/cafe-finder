import httpx
import respx
from fastapi.testclient import TestClient

from app import osm
from app.config import settings
from app.main import app

client = TestClient(app)
PARAMS = {"lat": -6.8915, "lng": 107.6107, "radius": 1500}

FAKE_OVERPASS = {"elements": [
    {"type": "way", "id": 222, "center": {"lat": -6.8950, "lon": 107.6150},
     "tags": {"amenity": "cafe", "name": "Far Cafe", "opening_hours": "Mo-Su off"}},
    {"type": "node", "id": 111, "lat": -6.8920, "lon": 107.6110,
     "tags": {"amenity": "cafe", "name": "Kopi Test", "opening_hours": "24/7",
              "internet_access": "wlan", "outdoor_seating": "yes",
              "addr:street": "Jalan Dago", "addr:housenumber": "1", "addr:city": "Bandung"}},
]}


@respx.mock
def test_nearby_returns_clean_shape_sorted_by_distance():
    route = respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, json=FAKE_OVERPASS))
    r = client.get("/api/cafes", params=PARAMS)
    assert r.status_code == 200
    first, second = r.json()
    assert first["id"] == "node/111" and first["name"] == "Kopi Test"
    assert first["wifi"] is True and first["outdoor_seating"] is True
    assert first["open_now"] is True and second["open_now"] is False
    assert first["address"] == "Jalan Dago 1, Bandung"
    assert first["distance_m"] < second["distance_m"]
    assert route.calls[0].request.headers["User-Agent"] == settings.user_agent


@respx.mock
def test_filters():
    respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, json=FAKE_OVERPASS))
    r = client.get("/api/cafes", params={**PARAMS, "open_now": True})
    assert [c["name"] for c in r.json()] == ["Kopi Test"]


@respx.mock
def test_second_search_uses_cache():
    route = respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, json=FAKE_OVERPASS))
    client.get("/api/cafes", params=PARAMS)
    client.get("/api/cafes", params=PARAMS)
    assert route.call_count == 1


def test_bad_radius_is_400():
    assert client.get("/api/cafes", params={**PARAMS, "radius": 99999}).status_code == 400


@respx.mock
def test_overpass_down_is_502(monkeypatch):
    monkeypatch.setattr(osm, "RETRY_DELAY", 0)
    route = respx.post(settings.overpass_url).mock(return_value=httpx.Response(504))
    r = client.get("/api/cafes", params=PARAMS)
    assert r.status_code == 502
    assert route.call_count == osm.MAX_RETRIES + 1


@respx.mock
def test_search_by_area_name():
    respx.get(url__startswith=f"{settings.nominatim_url}/search").mock(return_value=httpx.Response(
        200, json=[{"lat": "-6.8915", "lon": "107.6107", "display_name": "Dago, Bandung"}]))
    respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, json=FAKE_OVERPASS))
    r = client.get("/api/cafes/search", params={"q": "Dago, Bandung"})
    assert r.status_code == 200
    assert r.json()["center"]["label"] == "Dago, Bandung"
    assert len(r.json()["cafes"]) == 2


@respx.mock
def test_unknown_area_is_404():
    respx.get(url__startswith=f"{settings.nominatim_url}/search").mock(
        return_value=httpx.Response(200, json=[]))
    assert client.get("/api/cafes/search", params={"q": "zzznowhere"}).status_code == 404



@respx.mock
def test_details_after_a_search_need_no_extra_call():
    route = respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, json=FAKE_OVERPASS))
    client.get("/api/cafes", params=PARAMS)
    r = client.get("/api/cafes/node/111")
    assert r.status_code == 200 and r.json()["name"] == "Kopi Test"
    assert route.call_count == 1   # only the search went to Overpass

@respx.mock
def test_html_error_page_from_overpass_gives_502_not_a_crash():
    html = "<html><body>Error: runtime error: open64: No such file</body></html>"
    respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, text=html))
    r = client.get("/api/cafes", params=PARAMS)
    assert r.status_code == 502
    assert r.json()["error"] == "upstream_failed"