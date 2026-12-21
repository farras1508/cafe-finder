import json
import logging
import time
from typing import Any

from app.config import settings

log = logging.getLogger("cache")

PREFIX = "cafe:"  # every key we store in Redis starts with this


class MemoryCache:
    """Keeps values in this Python process. Used by the tests."""

    MAX_ITEMS = 1000

    def __init__(self) -> None:
        self._data: dict[str, tuple[float, Any]] = {}

    async def get(self, key: str) -> Any | None:
        item = self._data.get(key)
        if item is None or time.monotonic() > item[0]:
            self._data.pop(key, None)
            return None
        return item[1]

    async def set(self, key: str, value: Any, ttl: int) -> None:
        if len(self._data) >= self.MAX_ITEMS:
            self._data.pop(next(iter(self._data)))  # drop the oldest entry
        self._data[key] = (time.monotonic() + ttl, value)

    async def incr(self, key: str, ttl: int) -> int:
        """Add 1 to a counter that disappears after ttl seconds. Returns the new count."""
        count = (await self.get(key) or 0) + 1
        item = self._data.get(key)
        expires = item[0] if item else time.monotonic() + ttl  # keep the first expiry time
        self._data[key] = (expires, count)
        return count
    
    async def clear(self) -> None:
        self._data.clear()


class RedisCache:
    """Keeps values in Redis, so they survive restarts. If Redis is down, it acts as a miss."""

    RETRY_AFTER = 30  # seconds to skip Redis after it fails, instead of waiting for it on every call

    def __init__(self, url: str) -> None:
        import redis.asyncio as redis

        self._redis = redis.from_url(url, decode_responses=True,
                                     socket_connect_timeout=2, socket_timeout=2)
        self._down_until = 0.0

    def _is_down(self) -> bool:
        return time.monotonic() < self._down_until

    def _failed(self, e: Exception, what: str) -> None:
        log.warning("Redis unavailable (%s); %s. Skipping Redis for %d s", e, what, self.RETRY_AFTER)
        self._down_until = time.monotonic() + self.RETRY_AFTER

    async def get(self, key: str) -> Any | None:
        if self._is_down():
            return None
        try:
            raw = await self._redis.get(PREFIX + key)
        except Exception as e:
            self._failed(e, "treating as a cache miss")
            return None
        return json.loads(raw) if raw is not None else None

    async def set(self, key: str, value: Any, ttl: int) -> None:
        if self._is_down():
            return
        try:
            await self._redis.set(PREFIX + key, json.dumps(value), ex=ttl)
        except Exception as e:
            self._failed(e, f"not caching {key}")

    async def incr(self, key: str, ttl: int) -> int:
        """Add 1 to a counter that disappears after ttl seconds. If Redis is down, returns 0 (never blocks)."""
        if self._is_down():
            return 0
        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.incr(PREFIX + key)
                pipe.expire(PREFIX + key, ttl)
                count, _ = await pipe.execute()
            return count
        except Exception as e:
            self._failed(e, "skipping rate limit")
            return 0

    async def clear(self) -> None:
        async for key in self._redis.scan_iter(PREFIX + "*"):
            await self._redis.delete(key)

cache = RedisCache(settings.redis_url) if settings.cache_backend == "redis" else MemoryCache()