from __future__ import annotations

from dataclasses import dataclass

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


@dataclass(slots=True)
class AppState:
    """Shared application resources initialised during startup and torn down on shutdown."""

    redis: Redis
    session_factory: async_sessionmaker[AsyncSession]
