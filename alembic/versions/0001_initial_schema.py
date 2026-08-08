"""initial schema: personas, persona_preferences, persona_audit_log

Revision ID: 0001
Revises:
Create Date: 2026-07-23

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    
    # personas — primary persona data
    
    op.create_table(
        "personas",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("avatar_url", sa.Text(), nullable=True),
        sa.Column("bio", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    # Index for user search/lookup by display name (spec §3.2)
    op.create_index("idx_personas_display_name", "personas", ["display_name"])

    
    # persona_preferences — private per-user settings
    
    op.create_table(
        "persona_preferences",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("personas.user_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("theme", sa.Text(), nullable=False, server_default="system"),
        sa.Column(
            "notifications",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    
    # persona_audit_log — who changed what and when
    
    op.create_table(
        "persona_audit_log",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("field_changed", sa.Text(), nullable=False),
        sa.Column("old_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=True),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    # Fast lookup of all audit entries for a given user
    op.create_index("idx_audit_log_user_id", "persona_audit_log", ["user_id"])


def downgrade() -> None:
    op.drop_table("persona_audit_log")
    op.drop_table("persona_preferences")
    op.drop_index("idx_personas_display_name", table_name="personas")
    op.drop_table("personas")
