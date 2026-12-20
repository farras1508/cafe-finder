from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.hours import is_open_now
from app.ranking import haversine_m


def _coords(el: dict) -> tuple[float, float]:
    if "lat" in el:                       # node
        return el["lat"], el["lon"]
    c = el.get("center", {})              # way: Overpass gives its centre
    return c.get("lat", 0.0), c.get("lon", 0.0)


def _address(tags: dict) -> str | None:
    street = " ".join(p for p in (tags.get("addr:street"), tags.get("addr:housenumber")) if p)
    parts = [p for p in (street, tags.get("addr:city")) if p]
    return ", ".join(parts) or None


def _yes_no(value: str | None) -> bool | None:
    if value is None:
        return None
    value = value.lower()
    return True if value == "yes" else False if value == "no" else None


def _wifi(tags: dict) -> bool | None:
    value = tags.get("internet_access")
    if value is None:
        return None
    value = value.lower()
    if value in ("wlan", "wifi", "yes"):
        return True
    return False if value == "no" else None


class Cafe(BaseModel):
    id: str                          # e.g. "node/123456"
    name: str
    lat: float
    lng: float
    address: str | None = None
    opening_hours: str | None = None
    open_now: bool | None = None     # None = unknown
    wifi: bool | None = None
    outdoor_seating: bool | None = None
    distance_m: int | None = None
    score: float | None = None                   # 0-100 match score (Phase 3)
    score_parts: dict[str, float] | None = None  # points from each part of the score
    reasons: list[str] = []                      # "why it ranks here", for the UI

    @classmethod
    def from_osm(cls, el: dict, now: datetime,
                 origin: tuple[float, float] | None = None) -> "Cafe":
        tags = el.get("tags", {})
        lat, lng = _coords(el)
        return cls(
            id=f"{el['type']}/{el['id']}",
            name=tags.get("name", "Unnamed cafe"),
            lat=lat,
            lng=lng,
            address=_address(tags),
            opening_hours=tags.get("opening_hours"),
            open_now=is_open_now(tags.get("opening_hours"), now),
            wifi=_wifi(tags),
            outdoor_seating=_yes_no(tags.get("outdoor_seating")),
            distance_m=round(haversine_m(origin[0], origin[1], lat, lng)) if origin else None,
        )


class CafeDetail(Cafe):
    phone: str | None = None
    website: str | None = None
    cuisine: str | None = None
    takeaway: bool | None = None
    wheelchair: str | None = None
    osm_url: str
    directions_url: str

    @classmethod
    def from_osm(cls, el: dict, now: datetime,
                 origin: tuple[float, float] | None = None) -> "CafeDetail":
        tags = el.get("tags", {})
        base = Cafe.from_osm(el, now, origin).model_dump()
        return cls(
            **base,
            phone=tags.get("phone") or tags.get("contact:phone"),
            website=tags.get("website") or tags.get("contact:website"),
            cuisine=tags.get("cuisine"),
            takeaway=_yes_no(tags.get("takeaway")),
            wheelchair=tags.get("wheelchair"),
            osm_url=f"https://www.openstreetmap.org/{base['id']}",
            directions_url=f"https://www.google.com/maps/dir/?api=1&destination={base['lat']},{base['lng']}",
        )


class Center(BaseModel):
    lat: float
    lng: float
    label: str


class SearchResult(BaseModel):
    center: Center
    cafes: list[Cafe]



PLACE_ID_PATTERN = r"^(node|way)/\d+$"


class FavouriteIn(BaseModel):
    place_id: str = Field(..., pattern=PLACE_ID_PATTERN)
    note: str | None = Field(None, max_length=500)


class FavouriteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)  # lets us return database rows directly

    id: int
    place_id: str
    note: str | None
    created_at: datetime


class FeedbackIn(BaseModel):
    place_id: str = Field(..., pattern=PLACE_ID_PATTERN)
    liked: bool