from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings

_engine = create_async_engine(
    settings.database_url,
    echo=settings.debug,
    pool_pre_ping=True,
)

_session_factory = async_sessionmaker(
    bind=_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


def create_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the application's async session factory."""
    return _session_factory


async def dispose_engine() -> None:
    """Release all database connections cleanly on shutdown."""
    await _engine.dispose()
