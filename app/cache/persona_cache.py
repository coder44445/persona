from __future__ import annotations

import uuid

from redis.asyncio import Redis

from app.core.config import settings
from app.core.logging import logger


class PersonaCache:
    """Redis-backed read cache for public persona data.

    Design decisions
    * Stores raw JSON strings — the cache is schema-agnostic; the API layer
      handles Pydantic serialisation so we avoid importing API schemas here.
    * All Redis operations are wrapped in try/except: a Redis outage silently
      degrades to DB-only mode rather than returning 500s.
    * Key format: ``persona:v1:{user_id}`` — the ``v1`` prefix allows a clean
      cache bust by switching to ``v2`` when the stored schema changes.
    * No batch caching — too many key permutations for batch IDs; individual
      lookups already cover the hot path.
    """

    _KEY_PREFIX = "persona:v1"

    def __init__(self, redis: Redis, ttl: int) -> None:
        self._redis = redis
        self._ttl = ttl

    def _key(self, user_id: uuid.UUID) -> str:
        return f"{self._KEY_PREFIX}:{user_id}"

    async def get_raw(self, user_id: uuid.UUID) -> str | None:
        """Return a cached raw JSON string, or ``None`` on cache miss or error."""
        try:
            raw = await self._redis.get(self._key(user_id))
            if raw is None:
                return None
            value: str = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
            logger.debug("persona_cache_hit", user_id=str(user_id))
            return value
        except Exception as exc:
            # Redis unavailable — degrade gracefully, do not 500.
            logger.warning("persona_cache_get_error", user_id=str(user_id), error=str(exc))
            return None

    async def set_raw(self, user_id: uuid.UUID, json_str: str) -> None:
        """Write a raw JSON string to the cache with the configured TTL."""
        try:
            await self._redis.set(self._key(user_id), json_str, ex=self._ttl)
            logger.debug("persona_cache_set", user_id=str(user_id), ttl=self._ttl)
        except Exception as exc:
            logger.warning("persona_cache_set_error", user_id=str(user_id), error=str(exc))

    async def invalidate(self, user_id: uuid.UUID) -> None:
        """Remove a persona from the cache (call after PATCH or DELETE)."""
        try:
            deleted = await self._redis.delete(self._key(user_id))
            if deleted:
                logger.info("persona_cache_invalidated", user_id=str(user_id))
        except Exception as exc:
            logger.warning(
                "persona_cache_invalidate_error", user_id=str(user_id), error=str(exc)
            )


def make_persona_cache(redis: Redis) -> PersonaCache:
    """Convenience factory used by the FastAPI dependency."""
    return PersonaCache(redis=redis, ttl=settings.persona_cache_ttl)
