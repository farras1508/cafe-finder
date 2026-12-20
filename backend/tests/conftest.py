import pytest

from app.cache import cache


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()