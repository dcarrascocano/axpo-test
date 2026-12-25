"""create refresh_state table

Revision ID: 0003_refresh_state
Revises: 0002_refresh_locks
Create Date: 2026-12-20

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_refresh_state"
down_revision: str | Sequence[str] | None = "0002_refresh_locks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create shared refresh state table."""
    op.create_table(
        "refresh_state",
        sa.Column("state_name", sa.String(length=64), nullable=False),
        sa.Column("last_successful_refresh_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("state_name"),
    )


def downgrade() -> None:
    """Drop shared refresh state table."""
    op.drop_table("refresh_state")
