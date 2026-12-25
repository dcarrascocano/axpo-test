"""create weather_blocks table

Revision ID: 0001_weather_blocks
Revises:
Create Date: 2026-12-19

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001_weather_blocks"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the weather_blocks cache table and local_day index."""
    op.create_table(
        "weather_blocks",
        sa.Column("station_id", sa.String(length=20), nullable=False),
        sa.Column("local_day", sa.Date(), nullable=False),
        sa.Column("station_name", sa.String(length=120), nullable=False),
        sa.Column(
            "samples_payload",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("station_id", "local_day"),
    )
    op.create_index(
        "ix_weather_blocks_local_day",
        "weather_blocks",
        ["local_day"],
        unique=False,
    )


def downgrade() -> None:
    """Drop the local_day index and weather_blocks table."""
    op.drop_index("ix_weather_blocks_local_day", table_name="weather_blocks")
    op.drop_table("weather_blocks")
