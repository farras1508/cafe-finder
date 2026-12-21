import logging
import pathlib
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import osm
from app.config import settings
from app.db import Favourite, Feedback, Search, SessionLocal, get_db
from app.models import Cafe, CafeDetail, Center, FavouriteIn, FavouriteOut, FeedbackIn, SearchResult
from app.ranking import DEFAULT_WEIGHTS, Signals, match_score
from app.ratelimit import limit_searches

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("api")

DEVICE_ID_PATTERN = r"^[0-9a-fA-F-]{36}$"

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
        raise HTTPException(status_code=400, detail=f"Unknown timezone: {tz}") from None


@dataclass
class SearchOptions:
    radius: int
    open_now: bool
    wifi: bool
    outdoor: bool
    now: datetime
    sort: str
    weights: dict[str, float]
    device: str | None


def search_options(
    radius: int = Query(1500, ge=500, le=5000),
    open_now: bool = False,
    wifi: bool = False,
    outdoor: bool = False,
    tz: str = "UTC",
    sort: Literal["score", "distance"] = "score",
    w_quality: float = Query(DEFAULT_WEIGHTS["quality"], ge=0, le=1),
    w_distance: float = Query(DEFAULT_WEIGHTS["distance"], ge=0, le=1),
    w_open: float = Query(DEFAULT_WEIGHTS["open"], ge=0, le=1),
    w_pref: float = Query(DEFAULT_WEIGHTS["pref"], ge=0, le=1),
    x_device_id: str | None = Header(None, pattern=DEVICE_ID_PATTERN),
) -> SearchOptions:
    """The options both search routes share. The device ID is optional here:
    without it you still get a score, just not a personal one."""
    return SearchOptions(
        radius=radius, open_now=open_now, wifi=wifi, outdoor=outdoor, now=_now_in(tz), sort=sort,
        weights={"quality": w_quality, "distance": w_distance, "open": w_open, "pref": w_pref},
        device=x_device_id.lower() if x_device_id else None,
    )


def _load_signals(place_ids: list[str], device: str | None) -> dict[str, Signals]:
    """Thumbs up/down from everyone, plus this device's vote and favourites, per cafe.

    Only each device's LATEST vote on a cafe counts, so clicking 'like' 10 times is one like.
    If the database is down, everyone gets neutral signals instead of an error.
    """
    signals = {pid: Signals() for pid in place_ids}
    if not place_ids:
        return signals
    try:
        with SessionLocal() as db:
            votes = db.execute(
                select(Feedback.device_id, Feedback.place_id, Feedback.liked)
                .where(Feedback.place_id.in_(place_ids))
                .order_by(Feedback.created_at, Feedback.id)
            ).all()
            saved = set(db.scalars(
                select(Favourite.place_id)
                .where(Favourite.device_id == device, Favourite.place_id.in_(place_ids))
            )) if device else set()
    except Exception:
        log.exception("Could not load ranking signals; ranking without them")
        return signals

    latest: dict[tuple[str, str], bool] = {}
    for dev, pid, liked in votes:          # oldest first, so newer votes overwrite older ones
        latest[(dev, pid)] = liked
    for (dev, pid), liked in latest.items():
        s = signals[pid]
        if liked:
            s.likes += 1
        else:
            s.dislikes += 1
        if dev == device:
            s.my_vote = liked
    for pid in saved:
        signals[pid].saved = True
    return signals


async def _find_cafes(lat: float, lng: float, opts: SearchOptions) -> list[Cafe]:
    """Fetch, filter, score and sort the cafes around one point."""
    elements = await osm.search_nearby(lat, lng, opts.radius)
    cafes = [Cafe.from_osm(el, opts.now, origin=(lat, lng)) for el in elements]
    if opts.open_now:
        cafes = [c for c in cafes if c.open_now]
    if opts.wifi:
        cafes = [c for c in cafes if c.wifi]
    if opts.outdoor:
        cafes = [c for c in cafes if c.outdoor_seating]

    # The database call is not async, so run it in a thread to keep the server responsive
    signals = await run_in_threadpool(_load_signals, [c.id for c in cafes], opts.device)
    for c in cafes:
        c.score, c.score_parts, c.reasons = match_score(
            c.distance_m, c.open_now, opts.radius, signals[c.id], opts.weights)

    far = 10**9
    if opts.sort == "distance":
        return sorted(cafes, key=lambda c: c.distance_m if c.distance_m is not None else far)
    return sorted(cafes, key=lambda c: (-c.score, c.distance_m if c.distance_m is not None else far))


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


def _filters(opts: SearchOptions) -> dict:
    return {"open_now": opts.open_now, "wifi": opts.wifi, "outdoor": opts.outdoor, "sort": opts.sort}


def device_id(x_device_id: str = Header(..., pattern=DEVICE_ID_PATTERN)) -> str:
    """Each browser makes a random ID once and sends it as the X-Device-Id header."""
    return x_device_id.lower()


# ---------- cafes ----------

@app.get("/api/health")
async def health():
    return {"ok": True}


@app.get("/api/cafes", response_model=list[Cafe], dependencies=[Depends(limit_searches)])
async def nearby_cafes(
    background: BackgroundTasks,
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    opts: SearchOptions = Depends(search_options),
):
    result = await _find_cafes(lat, lng, opts)
    background.add_task(_log_search, lat, lng, opts.radius, None, _filters(opts), len(result))
    return result


@app.get("/api/cafes/search", response_model=SearchResult, dependencies=[Depends(limit_searches)])
async def search_area(
    background: BackgroundTasks,
    q: str = Query(..., min_length=2, max_length=100),
    opts: SearchOptions = Depends(search_options),
):
    place = await osm.geocode(q)
    if place is None:
        raise HTTPException(status_code=404, detail=f"Couldn't find a place called '{q}'")
    result = await _find_cafes(place["lat"], place["lng"], opts)
    background.add_task(_log_search, place["lat"], place["lng"], opts.radius, q,
                        _filters(opts), len(result))
    return SearchResult(center=Center(**place), cafes=result)


@app.get("/api/cafes/{osm_type}/{osm_id}", response_model=CafeDetail, dependencies=[Depends(limit_searches)])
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


# ---------- the website itself (only in the Docker image, where the built frontend is in ./static) ----------
# Mounted LAST, so every /api/... route above still wins.
STATIC_DIR = pathlib.Path(__file__).resolve().parent.parent / "static"
if STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="frontend")