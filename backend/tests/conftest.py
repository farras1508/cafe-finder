import asyncio
import os

# Tests never use your real Redis or Postgres: set this BEFORE importing the app
os.environ["CACHE_BACKEND"] = "memory"
os.environ["DATABASE_URL"] = "sqlite:///./test.db"

import pytest  # noqa: E402

from app.cache import cache  # noqa: E402
from app.db import Base, engine  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_state():
    """Every test starts with an empty cache and empty tables."""
    asyncio.run(cache.clear())
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield