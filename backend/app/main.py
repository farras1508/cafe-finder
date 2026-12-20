import logging
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Path, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import osm
from app.config import settings
from app.db import Favourite, Feedback, Search, SessionLocal, get_db
from app.models import (Cafe, CafeDetail, Center, FavouriteIn, FavouriteOut, FeedbackIn,
                        SearchResult)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("api")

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


# ---------- helpers ----------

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


def _log_search(lat: float, lng: float, radius: int, query: str | None,
                filters: dict, result_count: int) -> None:
    """Runs after the response is sent, so a slow or broken database never slows a search."""
    try:
        with SessionLocal() as db:
            db.add(Search(lat=lat, lng=lng, radius=radius, query=query,
                          filters=filters, result_count=result_count))
            db.commit()
    except Exception:
        log.exception("Could not save search")


def device_id(x_device_id: str = Header(..., pattern=r"^[0-9a-fA-F-]{36}$")) -> str:
    """Each browser makes a random ID once and sends it as the X-Device-Id header."""
    return x_device_id.lower()


# ---------- cafes ----------

@app.get("/api/health")
async def health():
    return {"ok": True}


@app.get("/api/cafes", response_model=list[Cafe])
async def nearby_cafes(
    background: BackgroundTasks,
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
    result = _filter_and_sort(cafes, open_now, wifi, outdoor)
    background.add_task(_log_search, lat, lng, radius, None,
                        {"open_now": open_now, "wifi": wifi, "outdoor": outdoor}, len(result))
    return result


@app.get("/api/cafes/search", response_model=SearchResult)
async def search_area(
    background: BackgroundTasks,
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
    result = _filter_and_sort(cafes, open_now, wifi, outdoor)
    background.add_task(_log_search, place["lat"], place["lng"], radius, q,
                        {"open_now": open_now, "wifi": wifi, "outdoor": outdoor}, len(result))
    return SearchResult(center=Center(**place), cafes=result)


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


# ---------- favourites ----------

@app.post("/api/favourites", response_model=FavouriteOut, status_code=201)
def add_favourite(body: FavouriteIn, device: str = Depends(device_id), db: Session = Depends(get_db)):
    fav = db.scalar(select(Favourite).where(Favourite.device_id == device,
                                            Favourite.place_id == body.place_id))
    if fav:                      # already saved: just update the note
        fav.note = body.note
    else:
        fav = Favourite(device_id=device, place_id=body.place_id, note=body.note)
        db.add(fav)
    db.commit()
    db.refresh(fav)
    return fav


@app.get("/api/favourites", response_model=list[FavouriteOut])
def list_favourites(device: str = Depends(device_id), db: Session = Depends(get_db)):
    rows = db.scalars(select(Favourite).where(Favourite.device_id == device)
                      .order_by(Favourite.created_at.desc()))
    return list(rows)


@app.delete("/api/favourites/{fav_id}", status_code=204)
def delete_favourite(fav_id: int, device: str = Depends(device_id), db: Session = Depends(get_db)):
    fav = db.get(Favourite, fav_id)
    if fav is None or fav.device_id != device:   # can't delete someone else's
        raise HTTPException(status_code=404, detail="Favourite not found")
    db.delete(fav)
    db.commit()
    return Response(status_code=204)


# ---------- feedback (thumbs up / down) ----------

@app.post("/api/feedback", status_code=201)
def add_feedback(body: FeedbackIn, device: str = Depends(device_id), db: Session = Depends(get_db)):
    db.add(Feedback(device_id=device, place_id=body.place_id, liked=body.liked))
    db.commit()
    return {"ok": True}