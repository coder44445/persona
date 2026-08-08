from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.logging import logger
from app.infrastructure.database.models.audit_log import PersonaAuditLog
from app.infrastructure.database.models.persona import Persona
from app.infrastructure.database.models.preferences import PersonaPreferences
from app.infrastructure.database.unit_of_work import UnitOfWork


class PersonaService:
    """Business logic for all persona operations.

    Accepts an injected ``session_factory`` so it can be swapped for a test
    factory in tests without touching any FastAPI-level dependency overrides.
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    
    # Personas
    

    async def create_or_get(
        self,
        user_id: uuid.UUID,
        display_name: str,
        avatar_url: str | None = None,
        bio: str | None = None,
    ) -> tuple[Persona, bool]:
        """Return (persona, created).

        Idempotent — if a persona already exists for ``user_id``, returns
        the existing one (created=False) rather than raising an error.
        This supports lazy provisioning (spec Option B) where any caller can
        drive creation without needing to coordinate with other services.
        """
        async with UnitOfWork(self._session_factory) as uow:
            existing = await uow.personas.get(user_id)
            if existing:
                logger.debug("persona_already_exists", user_id=str(user_id))
                return existing, False

            persona = Persona(
                user_id=user_id,
                display_name=display_name,
                avatar_url=avatar_url,
                bio=bio,
            )
            await uow.personas.create(persona)
            logger.info("persona_created", user_id=str(user_id))
            return persona, True

    async def get_public(self, user_id: uuid.UUID) -> Persona:
        """Fetch a persona by user_id; raise 404 if it doesn't exist."""
        async with UnitOfWork(self._session_factory) as uow:
            persona = await uow.personas.get(user_id)

        if persona is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No persona found for user_id={user_id}",
            )
        return persona

    async def update(
        self,
        user_id: uuid.UUID,
        actor: str,
        patch: dict,
    ) -> Persona:
        """Apply a partial update to a persona and write per-field audit log entries.

        ``actor`` is 'self' when the user edits their own persona, or
        'admin:<admin_user_id>' when a platform_admin acts on their behalf.
        ``patch`` is a dict of field→new_value with only the keys to change.
        """
        async with UnitOfWork(self._session_factory) as uow:
            persona = await uow.personas.get(user_id)
            if persona is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"No persona found for user_id={user_id}",
                )

            audit_entries: list[PersonaAuditLog] = []
            for field_name, new_value in patch.items():
                old_value = getattr(persona, field_name, None)
                if old_value != new_value:
                    setattr(persona, field_name, new_value)
                    audit_entries.append(
                        PersonaAuditLog(
                            user_id=user_id,
                            actor=actor,
                            field_changed=field_name,
                            old_value=str(old_value) if old_value is not None else None,
                            new_value=str(new_value) if new_value is not None else None,
                            changed_at=datetime.now(UTC),
                        )
                    )

            persona.updated_at = datetime.now(UTC)
            await uow.personas.save(persona)

            for entry in audit_entries:
                await uow.audit.append(entry)

            logger.info(
                "persona_updated",
                user_id=str(user_id),
                actor=actor,
                fields_changed=list(patch.keys()),
            )
            return persona

    async def delete(self, user_id: uuid.UUID) -> None:
        """Hard-delete a persona and its preferences (CASCADE).

        NOTE: The spec recommends keeping persona data when an Identity account
        is deleted/disabled — this endpoint is for explicit deletion requests
        only (e.g. user-initiated account deletion / GDPR right-to-be-forgotten).
        Soft-delete can be added in Phase 2 if moderation needs it.
        """
        async with UnitOfWork(self._session_factory) as uow:
            persona = await uow.personas.get(user_id)
            if persona is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"No persona found for user_id={user_id}",
                )
            await uow.personas.delete(user_id)
            logger.info("persona_deleted", user_id=str(user_id))

    async def get_batch(self, user_ids: list[uuid.UUID]) -> list[Persona]:
        """Bulk-fetch up to ``BATCH_MAX_IDS`` personas in a single query.

        Returns only the personas that exist — missing IDs are silently omitted
        (the caller decides whether absence is an error).
        """
        if len(user_ids) > settings.batch_max_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Batch size {len(user_ids)} exceeds maximum of "
                    f"{settings.batch_max_ids}. Split the request."
                ),
            )
        async with UnitOfWork(self._session_factory) as uow:
            return await uow.personas.get_batch(user_ids)

    
    # Preferences
    async def get_preferences(self, user_id: uuid.UUID) -> PersonaPreferences:
        """Return preferences, creating defaults if they don't exist yet.

        Verifies the persona exists first — raises 404 if not.
        """
        async with UnitOfWork(self._session_factory) as uow:
            persona = await uow.personas.get(user_id)
            if persona is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"No persona found for user_id={user_id}",
                )
            prefs = await uow.preferences.get(user_id)
            if prefs is None:
                prefs = PersonaPreferences(user_id=user_id)
                await uow.preferences.upsert(prefs)
            return prefs

    async def update_preferences(
        self, user_id: uuid.UUID, patch: dict
    ) -> PersonaPreferences:
        """Upsert preferences for a user."""
        async with UnitOfWork(self._session_factory) as uow:
            persona = await uow.personas.get(user_id)
            if persona is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"No persona found for user_id={user_id}",
                )
            prefs = await uow.preferences.get(user_id) or PersonaPreferences(user_id=user_id)
            for field_name, value in patch.items():
                setattr(prefs, field_name, value)
            prefs.updated_at = datetime.now(UTC)
            await uow.preferences.upsert(prefs)
            logger.info("preferences_updated", user_id=str(user_id))
            return prefs

    async def search_by_name(
        self, query: str, limit: int, offset: int
    ) -> list[Persona]:
        """Return personas whose display_name contains ``query`` (case-insensitive).

        Backed by the GIN trigram index — efficient for arbitrary substring matches.
        """
        async with UnitOfWork(self._session_factory) as uow:
            return await uow.personas.search_by_name(
                query=query, limit=limit, offset=offset
            )
