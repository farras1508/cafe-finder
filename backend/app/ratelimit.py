"""Stops one visitor from flooding the free OpenStreetMap servers through our app."""
import time

from fastapi import HTTPException, Request

from app.cache import cache
from app.config import settings

WINDOW = 60  # seconds


async def limit_searches(request: Request) -> None:
    """FastAPI dependency: allow `searches_per_minute` requests per IP per minute, then answer 429."""
    limit = settings.searches_per_minute
    if limit <= 0:
        return
    ip = request.client.host if request.client else "unknown"
    window = int(time.time() // WINDOW)            # changes every minute: 0-59 s, 60-119 s, ...
    count = await cache.incr(f"rate:{ip}:{window}", WINDOW)
    if count > limit:
        retry_after = WINDOW - int(time.time() % WINDOW)
        raise HTTPException(
            status_code=429,
            detail=f"Too many searches. Please wait {retry_after} seconds and try again.",
            headers={"Retry-After": str(retry_after)},
        )