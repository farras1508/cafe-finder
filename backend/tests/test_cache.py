import asyncio

from app.cache import RedisCache


class BrokenRedis:
    """Pretends to be a Redis server that is down, and counts how often we tried it."""

    def __init__(self):
        self.calls = 0

    async def get(self, key):
        self.calls += 1
        raise ConnectionError("Redis is down")

    async def set(self, key, value, ex):
        self.calls += 1
        raise ConnectionError("Redis is down")


def test_redis_down_is_tried_once_then_skipped():
    cache = RedisCache("redis://localhost:6379/0")
    cache._redis = BrokenRedis()

    async def use_it():
        assert await cache.get("a") is None           # fails: Redis is marked as down
        for i in range(50):                            # a search caches ~50 cafes...
            await cache.set(f"detail:{i}", {"x": i}, 60)
        assert await cache.get("b") is None
        assert await cache.incr("rate:x", 60) == 0     # ...and the rate limit never blocks

    asyncio.run(use_it())
    assert cache._redis.calls == 1                     # only the first call waited for Redis


def test_redis_is_tried_again_after_the_pause():
    cache = RedisCache("redis://localhost:6379/0")
    cache._redis = BrokenRedis()
    asyncio.run(cache.get("a"))
    cache._down_until = 0                              # pretend 30 seconds have passed
    asyncio.run(cache.get("a"))
    assert cache._redis.calls == 2