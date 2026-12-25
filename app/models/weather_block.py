"""SQLAlchemy ORM model for cached station/local-day weather blocks."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, Index, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

JSON_PAYLOAD_TYPE = JSON().with_variant(JSONB(), "postgresql")


class WeatherBlock(Base):
    """One cached station dataset for a single Europe/Madrid local day."""

    __tablename__ = "weather_blocks"
    __table_args__ = (
        Index("ix_weather_blocks_local_day", "local_day"),
    )

    station_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    local_day: Mapped[date] = mapped_column(Date, primary_key=True)
    station_name: Mapped[str] = mapped_column(String(120), nullable=False)
    samples_payload: Mapped[list[dict[str, object]]] = mapped_column(
        JSON_PAYLOAD_TYPE,
        nullable=False,
    )
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
