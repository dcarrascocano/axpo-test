"""SQLAlchemy ORM model for distributed refresh locks."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RefreshLock(Base):
    """Single-row lock with owner token and expiration for one refresh cycle."""

    __tablename__ = "refresh_locks"
    __table_args__ = (
        Index("ix_refresh_locks_expires_at", "expires_at"),
    )

    lock_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_token: Mapped[str] = mapped_column(String(64), nullable=False)
    acquired_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
