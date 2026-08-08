from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.models.persona import Persona


class PersonaRepository:
    """Data access for the ``personas`` table."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: uuid.UUID) -> Persona | None:
        result = await self.session.execute(
            select(Persona).where(Persona.user_id == user_id)
        )
        return result.scalar_one_or_none()

    async def create(self, persona: Persona) -> None:
        self.session.add(persona)
        await self.session.flush()

    async def save(self, persona: Persona) -> None:
        """Persist changes to an already-tracked Persona instance."""
        self.session.add(persona)
        await self.session.flush()

    async def delete(self, user_id: uuid.UUID) -> None:
        await self.session.execute(
            delete(Persona).where(Persona.user_id == user_id)
        )
        await self.session.flush()

    async def get_batch(self, user_ids: list[uuid.UUID]) -> list[Persona]:
        """Fetch multiple personas in a single query — used by the batch endpoint."""
        if not user_ids:
            return []
        result = await self.session.execute(
            select(Persona).where(Persona.user_id.in_(user_ids))
        )
        return list(result.scalars().all())

    async def search_by_name(
        self, query: str, limit: int, offset: int
    ) -> list[Persona]:
        """Case-insensitive substring search on display_name.

        Uses ILIKE with the GIN trigram index (idx_personas_display_name_trgm)
        created in migration 0002 for efficient '%query%' matching.
        """
        result = await self.session.execute(
            select(Persona)
            .where(Persona.display_name.ilike(f"%{query}%"))
            .order_by(Persona.display_name)
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())
