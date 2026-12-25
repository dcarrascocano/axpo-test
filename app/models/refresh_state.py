"""SQLAlchemy ORM model for shared refresh coordination state."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RefreshState(Base):
    """Shared timestamp of the last successful refresh across workers."""

    __tablename__ = "refresh_state"

    state_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_successful_refresh_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
