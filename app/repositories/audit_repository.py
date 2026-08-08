from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.models.audit_log import PersonaAuditLog


class AuditRepository:
    """Append-only data access for the ``persona_audit_log`` table."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def append(self, entry: PersonaAuditLog) -> None:
        """Write a single audit log entry.  Never updates or deletes existing rows."""
        self.session.add(entry)
        await self.session.flush()
