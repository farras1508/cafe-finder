import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.ranking import (
    Signals,
    bayes_like_rate,
    distance_score,
    haversine_m,
    match_score,
    normalise,
    open_score,
    pref_score,
)

# ---------- unit tests: each part of the score ----------


def test_haversine_one_degree_of_latitude_is_about_111_km():
    assert haversine_m(0, 0, 1, 0) == pytest.approx(111_195, rel=0.001)


def test_bayes_no_votes_is_neutral():
    assert bayes_like_rate(0, 0) == 0.5


def test_bayes_few_votes_do_not_beat_many():
    one_of_one = bayes_like_rate(1, 0)        # 100% liked, 1 vote
    forty_of_fifty = bayes_like_rate(40, 10)  # 80% liked, 50 votes
    assert forty_of_fifty > one_of_one


def test_distance_score():
    assert distance_score(0, 1000) == 1.0
    assert distance_score(500, 1000) == 0.5
    assert distance_score(1500, 1000) == 0.0    # outside the circle never goes negative
    assert distance_score(None, 1000) == 0.0


def test_open_score():
    assert (open_score(True), open_score(None), open_score(False)) == (1.0, 0.5, 0.0)


def test_pref_score():
    assert pref_score(saved=False, my_vote=None) == 0.5
    assert pref_score(saved=True, my_vote=None) == 1.0
    assert pref_score(saved=False, my_vote=True) == 1.0
    assert pref_score(saved=True, my_vote=False) == 0.0   # a thumbs down wins


def test_weights_are_scaled_to_add_up_to_1():
    assert normalise({"a": 2, "b": 2}) == {"a": 0.5, "b": 0.5}
    assert sum(normalise({"quality": 0, "distance": 0, "open": 0, "pref": 0}).values()) == pytest.approx(1)


def test_match_score_parts_add_up_and_explain_themselves():
    score, parts, reasons = match_score(250, True, 1000, Signals(likes=3, dislikes=1, saved=True))
    assert score == pytest.approx(sum(parts.values()), abs=0.2)
    assert 0 <= score <= 100
    assert reasons == ["250 m away", "Open now", "You saved this", "3 of 4 people liked this"]


def test_perfect_cafe_scores_close_to_100():
    score, _, _ = match_score(0, True, 1000, Signals(likes=1000, my_vote=True))
    assert score > 99


# ---------- API tests: the score changes the order ----------

client = TestClient(app)
ME = {"X-Device-Id": "11111111-1111-1111-1111-111111111111"}
SOMEONE_ELSE = {"X-Device-Id": "22222222-2222-2222-2222-222222222222"}
PARAMS = {"lat": -6.8915, "lng": 107.6107, "radius": 1500}

# Two cafes with unknown hours: "Near" is ~60 m away, "Further" is ~500 m away
TWO_CAFES = {"elements": [
    {"type": "node", "id": 1, "lat": -6.8920, "lon": 107.6110, "tags": {"amenity": "cafe", "name": "Near"}},
    {"type": "node", "id": 2, "lat": -6.8940, "lon": 107.6145, "tags": {"amenity": "cafe", "name": "Further"}},
]}


def names(r):
    return [c["name"] for c in r.json()]


@respx.mock
def test_closest_wins_when_nothing_else_is_known():
    respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, json=TWO_CAFES))
    r = client.get("/api/cafes", params=PARAMS)
    assert names(r) == ["Near", "Further"]
    first = r.json()[0]
    assert set(first["score_parts"]) == {"quality", "distance", "open", "pref"}
    assert "Hours unknown" in first["reasons"]


@respx.mock
def test_saving_a_cafe_moves_it_up_for_me_only():
    respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, json=TWO_CAFES))
    client.post("/api/favourites", json={"place_id": "node/2"}, headers=ME)
    assert names(client.get("/api/cafes", params=PARAMS, headers=ME)) == ["Further", "Near"]
    assert names(client.get("/api/cafes", params=PARAMS, headers=SOMEONE_ELSE)) == ["Near", "Further"]


@respx.mock
def test_only_my_latest_vote_counts():
    respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, json=TWO_CAFES))
    for _ in range(3):
        client.post("/api/feedback", json={"place_id": "node/1", "liked": True}, headers=ME)
    client.post("/api/feedback", json={"place_id": "node/1", "liked": False}, headers=ME)
    near = client.get("/api/cafes", params=PARAMS, headers=ME).json()
    near = next(c for c in near if c["name"] == "Near")
    assert "0 of 1 people liked this" in near["reasons"]
    assert "You disliked this" in near["reasons"]


@respx.mock
def test_sort_by_distance_ignores_the_score():
    respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, json=TWO_CAFES))
    client.post("/api/favourites", json={"place_id": "node/2"}, headers=ME)
    r = client.get("/api/cafes", params={**PARAMS, "sort": "distance"}, headers=ME)
    assert names(r) == ["Near", "Further"]


@respx.mock
def test_weights_change_the_order():
    respx.post(settings.overpass_url).mock(return_value=httpx.Response(200, json=TWO_CAFES))
    client.post("/api/favourites", json={"place_id": "node/2"}, headers=ME)
    only_distance = {**PARAMS, "w_quality": 0, "w_distance": 1, "w_open": 0, "w_pref": 0}
    assert names(client.get("/api/cafes", params=only_distance, headers=ME)) == ["Near", "Further"]


def test_bad_sort_or_weight_is_400():
    assert client.get("/api/cafes", params={**PARAMS, "sort": "rating"}).status_code == 400
    assert client.get("/api/cafes", params={**PARAMS, "w_open": 5}).status_code == 400