"""Unit tests for PersonaCache.

All Redis interactions are mocked — no real Redis required.
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.cache.persona_cache import PersonaCache

ALICE_ID = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001")
_ALICE_JSON = (
    '{"user_id":"aaaaaaaa-0000-0000-0000-000000000001",'
    '"display_name":"Nova","avatar_url":null,"bio":null}'
)


def _make_redis(**method_returns) -> MagicMock:
    redis = MagicMock()
    for name, val in method_returns.items():
        if isinstance(val, Exception):
            setattr(redis, name, AsyncMock(side_effect=val))
        else:
            setattr(redis, name, AsyncMock(return_value=val))
    return redis



# get_raw



@pytest.mark.asyncio
async def test_cache_hit_returns_json():
    redis = _make_redis(get=_ALICE_JSON)
    cache = PersonaCache(redis=redis, ttl=60)

    result = await cache.get_raw(ALICE_ID)

    assert result == _ALICE_JSON
    redis.get.assert_awaited_once_with(f"persona:v1:{ALICE_ID}")


@pytest.mark.asyncio
async def test_cache_miss_returns_none():
    redis = _make_redis(get=None)
    cache = PersonaCache(redis=redis, ttl=60)

    result = await cache.get_raw(ALICE_ID)

    assert result is None


@pytest.mark.asyncio
async def test_cache_get_redis_error_returns_none_silently():
    """Redis unavailability must degrade gracefully — no exception propagated."""
    redis = _make_redis(get=ConnectionError("Redis down"))
    cache = PersonaCache(redis=redis, ttl=60)

    result = await cache.get_raw(ALICE_ID)

    assert result is None  # silent failure, not a raised exception



# set_raw



@pytest.mark.asyncio
async def test_cache_set_calls_setex_with_ttl():
    redis = _make_redis(set=None)
    cache = PersonaCache(redis=redis, ttl=60)

    await cache.set_raw(ALICE_ID, _ALICE_JSON)

    redis.set.assert_awaited_once_with(f"persona:v1:{ALICE_ID}", _ALICE_JSON, ex=60)


@pytest.mark.asyncio
async def test_cache_set_redis_error_is_silent():
    redis = _make_redis(set=ConnectionError("Redis down"))
    cache = PersonaCache(redis=redis, ttl=60)

    # Should not raise
    await cache.set_raw(ALICE_ID, _ALICE_JSON)




# invalidate



@pytest.mark.asyncio
async def test_cache_invalidate_deletes_key():
    redis = _make_redis(delete=1)
    cache = PersonaCache(redis=redis, ttl=60)

    await cache.invalidate(ALICE_ID)

    redis.delete.assert_awaited_once_with(f"persona:v1:{ALICE_ID}")


@pytest.mark.asyncio
async def test_cache_invalidate_redis_error_is_silent():
    redis = _make_redis(delete=ConnectionError("Redis down"))
    cache = PersonaCache(redis=redis, ttl=60)

    # Should not raise
    await cache.invalidate(ALICE_ID)



# Cache through integration (miss → set → hit)



@pytest.mark.asyncio
async def test_cache_miss_then_hit_cycle():
    """Verify get_raw / set_raw / get_raw round-trip works correctly."""
    stored: dict[str, str] = {}

    async def mock_get(key):
        return stored.get(key)

    async def mock_set(key, value, ex=None):
        stored[key] = value

    redis = MagicMock()
    redis.get = AsyncMock(side_effect=mock_get)
    redis.set = AsyncMock(side_effect=mock_set)

    cache = PersonaCache(redis=redis, ttl=60)

    # First call: miss
    assert await cache.get_raw(ALICE_ID) is None

    # Populate cache
    await cache.set_raw(ALICE_ID, _ALICE_JSON)

    # Second call: hit
    result = await cache.get_raw(ALICE_ID)
    assert result == _ALICE_JSON
