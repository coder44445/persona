from __future__ import annotations

from redis.asyncio import Redis

from app.core.config import settings


def create_redis_client() -> Redis:
    """Return an async Redis client connected to the configured URL."""
    return Redis.from_url(settings.redis_url, decode_responses=True)
