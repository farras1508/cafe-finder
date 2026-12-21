import asyncio
import logging
import time

import httpx

from app.cache import cache
from app.config import settings

log = logging.getLogger("osm")

MAX_RETRIES = 3
RETRY_DELAY = 1.0          # seconds, doubles each retry
NEARBY_TTL = 60 * 60       # cafes don't move; open_now is computed per request
GEOCODE_TTL = 24 * 60 * 60
DETAIL_TTL = 24 * 60 * 60

_nominatim_lock = asyncio.Lock()
_last_nominatim_call = 0.0


class OSMError(Exception):
    """Overpass or Nominatim failed; the API turns this into a 502."""


async def _cache_get(key: str):
    hit = await cache.get(key)
    log.info("cache %s %s", "HIT" if hit is not None else "MISS", key)
    return hit


async def _send(method: str, url: str, *, data: dict | None = None,
                params: dict | None = None) -> httpx.Response:
    headers = {"User-Agent": settings.user_agent}
    delay = RETRY_DELAY
    async with httpx.AsyncClient(timeout=90) as client:
        for attempt in range(MAX_RETRIES + 1):
            log.info("OSM call %s %s attempt=%d", method, url, attempt + 1)
            try:
                r = await client.request(method, url, headers=headers, data=data, params=params)
            except httpx.HTTPError as e:
                if attempt == MAX_RETRIES:
                    raise OSMError(f"Network error talking to {url}: {e}") from e
            else:
                if r.status_code == 429 or r.status_code >= 500:   # busy: back off
                    if attempt == MAX_RETRIES:
                        raise OSMError(f"{url} returned {r.status_code} after {MAX_RETRIES + 1} tries")
                elif r.is_error:
                    raise OSMError(f"{url} returned {r.status_code}")
                else:
                    return r
            await asyncio.sleep(delay)
            delay *= 2
    raise OSMError("unreachable")

def _json(r: httpx.Response):
    """Busy OSM servers sometimes answer "200 OK" with an HTML error page instead of JSON."""
    try:
        return r.json()
    except ValueError as e:
        raise OSMError(f"{r.url.host} sent a reply that isn't JSON (it is probably busy)") from e

async def _overpass(query: str) -> list[dict]:
    r = await _send("POST", settings.overpass_url, data={"data": query})
    body = _json(r)
    remark = body.get("remark", "")
    if "error" in remark.lower() and not body.get("elements"):
        raise OSMError(f"Overpass: {remark}")
    return body.get("elements", [])


async def search_nearby(lat: float, lng: float, radius_m: int) -> list[dict]:
    key = f"nearby:{lat:.4f}:{lng:.4f}:{radius_m}"
    if (hit := await _cache_get(key)) is not None:
        return hit
    query = f"""
    [out:json][timeout:25];
    (
      node["amenity"="cafe"](around:{radius_m},{lat},{lng});
      way["amenity"="cafe"](around:{radius_m},{lat},{lng});
    );
    out center tags;
    """
    elements = await _overpass(query)
    await cache.set(key, elements, NEARBY_TTL)
    for el in elements:  # we already have every cafe's tags, so "Details" needs no extra call
        await cache.set(f"detail:{el['type']}:{el['id']}", el, DETAIL_TTL)
    return elements


async def get_details(osm_type: str, osm_id: int) -> dict | None:
    key = f"detail:{osm_type}:{osm_id}"
    if (hit := await _cache_get(key)) is not None:
        return hit
    elements = await _overpass(f"[out:json][timeout:25];{osm_type}({osm_id});out center tags;")
    element = elements[0] if elements else None
    if element:
        await cache.set(key, element, DETAIL_TTL)
    return element


async def geocode(q: str) -> dict | None:
    """Area name -> {"lat", "lng", "label"} using Nominatim (max 1 request/second)."""
    global _last_nominatim_call
    key = f"geo:{q.strip().lower()}"
    if (hit := await _cache_get(key)) is not None:
        return hit
    async with _nominatim_lock:
        wait = 1.0 - (time.monotonic() - _last_nominatim_call)
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            r = await _send("GET", f"{settings.nominatim_url}/search",
                            params={"q": q, "format": "jsonv2", "limit": 1})
        finally:
            _last_nominatim_call = time.monotonic()
    results = _json(r)
    if not results:
        return None
    top = results[0]
    place = {"lat": float(top["lat"]), "lng": float(top["lon"]), "label": top.get("display_name", q)}
    await cache.set(key, place, GEOCODE_TTL)
    return place