"""Phase 2 migration: add pg_trgm extension and GIN trigram index on personas.display_name.

Why trigram instead of plain btree?
    The btree index created in 0001 only accelerates prefix matches (display_name LIKE 'Nova%').
    Trigram GIN handles arbitrary substring queries (LIKE '%ova%') efficiently — essential
    for a search box that matches on any part of a display name.

Pre-requisite: pg_trgm module ships with PostgreSQL by default (no extra apt packages needed).

Revision ID: 0002
Revises: 0001
Create Date: 2026-07-24
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Enable the pg_trgm extension (idempotent — IF NOT EXISTS is safe to re-run).
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    # GIN trigram index — powers ILIKE '%query%' on display_name.
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_personas_display_name_trgm
        ON personas USING GIN (display_name gin_trgm_ops)
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_personas_display_name_trgm")
    # We intentionally do NOT drop the pg_trgm extension on downgrade — other indexes
    # or queries in the database may depend on it.
