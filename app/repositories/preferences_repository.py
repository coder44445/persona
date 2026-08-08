from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.models.preferences import PersonaPreferences


class PreferencesRepository:
    """Data access for the ``persona_preferences`` table."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: uuid.UUID) -> PersonaPreferences | None:
        result = await self.session.execute(
            select(PersonaPreferences).where(PersonaPreferences.user_id == user_id)
        )
        return result.scalar_one_or_none()

    async def upsert(self, prefs: PersonaPreferences) -> None:
        """Insert or update a preferences row (SQLAlchemy merge handles both)."""
        merged = await self.session.merge(prefs)
        await self.session.flush()
        # Sync the in-memory object with the merged instance so callers see DB-generated values.
        prefs.theme = merged.theme
        prefs.notifications = merged.notifications
        prefs.updated_at = merged.updated_at
