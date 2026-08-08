from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Index, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.database.base import Base

if TYPE_CHECKING:
    from app.infrastructure.database.models.preferences import PersonaPreferences


class Persona(Base):
    """Primary persona data — public-facing identity for a platform user.

    ``user_id`` is the UUID copied from Identity's user record.
    There is no FK constraint across service databases (see spec §3.1).
    """

    __tablename__ = "personas"
    __table_args__ = (
        Index("idx_personas_display_name", "display_name"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True
    )
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    bio: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        default=datetime.utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        default=datetime.utcnow,
    )

    # Relationship — loaded on demand; not eagerly fetched on public reads.
    preferences: Mapped[PersonaPreferences] = relationship(  # noqa: F821
        back_populates="persona",
        uselist=False,
        lazy="select",
        cascade="all, delete-orphan",
    )
