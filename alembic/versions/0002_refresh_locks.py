"""create refresh_locks table

Revision ID: 0002_refresh_locks
Revises: 0001_weather_blocks
Create Date: 2026-12-19

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_refresh_locks"
down_revision: str | Sequence[str] | None = "0001_weather_blocks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create distributed refresh lock table and expiry index."""
    op.create_table(
        "refresh_locks",
        sa.Column("lock_name", sa.String(length=64), nullable=False),
        sa.Column("owner_token", sa.String(length=64), nullable=False),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("lock_name"),
    )
    op.create_index(
        "ix_refresh_locks_expires_at",
        "refresh_locks",
        ["expires_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop refresh lock index and table."""
    op.drop_index("ix_refresh_locks_expires_at", table_name="refresh_locks")
    op.drop_table("refresh_locks")
