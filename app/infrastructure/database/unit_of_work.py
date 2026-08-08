from __future__ import annotations

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infrastructure.database.session import create_session_factory
from app.repositories.audit_repository import AuditRepository
from app.repositories.persona_repository import PersonaRepository
from app.repositories.preferences_repository import PreferencesRepository

logger = structlog.get_logger(__name__)


class UnitOfWork:
    """Coordinates a single database transaction across all Persona repositories.

    Usage::

        async with UnitOfWork() as uow:
            persona = await uow.personas.get(user_id)
            ...  # mutate
        # commit happens automatically on __aexit__ if no exception was raised.
        # rollback happens automatically if an exception propagates.

    A custom ``session_factory`` can be injected for testing.
    """

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession] | None = None
    ) -> None:
        self._session_factory = session_factory or create_session_factory()
        self.session: AsyncSession | None = None
        self.personas: PersonaRepository | None = None
        self.preferences: PreferencesRepository | None = None
        self.audit: AuditRepository | None = None

    async def __aenter__(self) -> UnitOfWork:
        self.session = self._session_factory()
        self.personas = PersonaRepository(self.session)
        self.preferences = PreferencesRepository(self.session)
        self.audit = AuditRepository(self.session)
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool | None:
        assert self.session is not None

        if exc:
            logger.warning(
                "database_transaction_rollback",
                exc_type=exc_type.__name__ if exc_type else None,
                error=str(exc) if exc else None,
            )
            await self.session.rollback()
        else:
            await self.session.commit()

        await self.session.close()
        # Return False so exceptions always propagate to the caller.
        return False
