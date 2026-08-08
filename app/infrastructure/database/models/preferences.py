from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.database.base import Base

if TYPE_CHECKING:
    from app.infrastructure.database.models.persona import Persona


class PersonaPreferences(Base):
    """Private per-user preferences (theme, notification settings).

    Only the owning user can read or write these (never exposed by public persona reads).
    """

    __tablename__ = "persona_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("personas.user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    theme: Mapped[str] = mapped_column(
        Text, nullable=False, server_default="system", default="system"
    )
    # JSONB allows arbitrary notification channel toggles without schema churn.
    notifications: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        server_default="{}",
        default=dict,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        default=datetime.utcnow,
    )

    persona: Mapped[Persona] = relationship(  # noqa: F821
        "Persona", back_populates="preferences"
    )