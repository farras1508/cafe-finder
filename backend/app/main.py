import logging
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import osm
from app.config import settings
from app.models import Cafe, CafeDetail, Center, SearchResult

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="Cafe Finder API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def bad_input(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400,
                        content={"error": "bad_input", "detail": jsonable_encoder(exc.errors())})


@app.exception_handler(osm.OSMError)
async def osm_failed(request: Request, exc: osm.OSMError):
    return JSONResponse(status_code=502, content={"error": "upstream_failed", "detail": str(exc)})


def _now_in(tz: str) -> datetime:
    try:
        return datetime.now(ZoneInfo(tz))
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(status_code=400, detail=f"Unknown timezone: {tz}")


def _filter_and_sort(cafes: list[Cafe], open_now: bool, wifi: bool, outdoor: bool) -> list[Cafe]:
    if open_now:
        cafes = [c for c in cafes if c.open_now]
    if wifi:
        cafes = [c for c in cafes if c.wifi]
    if outdoor:
        cafes = [c for c in cafes if c.outdoor_seating]
    return sorted(cafes, key=lambda c: c.distance_m if c.distance_m is not None else 10**9)


@app.get("/api/health")
async def health():
    return {"ok": True}


@app.get("/api/cafes", response_model=list[Cafe])
async def nearby_cafes(
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    radius: int = Query(1500, ge=500, le=5000),
    open_now: bool = False,
    wifi: bool = False,
    outdoor: bool = False,
    tz: str = "UTC",
):
    now = _now_in(tz)
    elements = await osm.search_nearby(lat, lng, radius)
    cafes = [Cafe.from_osm(el, now, origin=(lat, lng)) for el in elements]
    return _filter_and_sort(cafes, open_now, wifi, outdoor)


@app.get("/api/cafes/search", response_model=SearchResult)
async def search_area(
    q: str = Query(..., min_length=2, max_length=100),
    radius: int = Query(1500, ge=500, le=5000),
    open_now: bool = False,
    wifi: bool = False,
    outdoor: bool = False,
    tz: str = "UTC",
):
    now = _now_in(tz)
    place = await osm.geocode(q)
    if place is None:
        raise HTTPException(status_code=404, detail=f"Couldn't find a place called '{q}'")
    elements = await osm.search_nearby(place["lat"], place["lng"], radius)
    cafes = [Cafe.from_osm(el, now, origin=(place["lat"], place["lng"])) for el in elements]
    return SearchResult(center=Center(**place),
                        cafes=_filter_and_sort(cafes, open_now, wifi, outdoor))


@app.get("/api/cafes/{osm_type}/{osm_id}", response_model=CafeDetail)
async def cafe_detail(
    osm_type: str = Path(..., pattern=r"^(node|way)$"),
    osm_id: int = Path(..., gt=0),
    tz: str = "UTC",
):
    now = _now_in(tz)
    element = await osm.get_details(osm_type, osm_id)
    if element is None:
        raise HTTPException(status_code=404, detail="Cafe not found")
    return CafeDetail.from_osm(element, now)