"""create rate_limit_counters table

Revision ID: 0004_rate_limit_counters
Revises: 0003_refresh_state
Create Date: 2026-12-21

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_rate_limit_counters"
down_revision: str | Sequence[str] | None = "0003_refresh_state"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create shared fixed-window rate-limit counters table."""
    op.create_table(
        "rate_limit_counters",
        sa.Column("bucket_key", sa.String(length=200), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("bucket_key"),
    )
    op.create_index(
        "ix_rate_limit_counters_window_start",
        "rate_limit_counters",
        ["window_start"],
        unique=False,
    )


def downgrade() -> None:
    """Drop rate-limit counters index and table."""
    op.drop_index(
        "ix_rate_limit_counters_window_start",
        table_name="rate_limit_counters",
    )
    op.drop_table("rate_limit_counters")
