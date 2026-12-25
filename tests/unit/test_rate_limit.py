"""Tests for the SQL-backed shared rate limiter."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.exceptions import DataStoreError
from app.models import Base
from app.services.rate_limit import SqlRateLimiter


class MutableClock:
    """Mutable UTC clock for rate-limit window tests."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now = self.now + timedelta(**kwargs)


async def _build_limiter(clock: MutableClock | None = None):
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    limiter = SqlRateLimiter(engine=engine, clock=clock)
    return limiter, engine


async def test_allows_up_to_limit_and_blocks_extra_requests() -> None:
    clock = MutableClock(datetime(2026, 7, 1, 12, 0, 10, tzinfo=UTC))
    limiter, engine = await _build_limiter(clock)
    try:
        assert await limiter.allow("GET:/weather:client-a", 2) is True
        assert await limiter.allow("GET:/weather:client-a", 2) is True
        assert await limiter.allow("GET:/weather:client-a", 2) is False
        assert await limiter.allow("GET:/weather:client-b", 2) is True
    finally:
        await limiter.aclose()
        await engine.dispose()


async def test_counter_resets_in_next_minute_window() -> None:
    clock = MutableClock(datetime(2026, 7, 1, 12, 0, 59, tzinfo=UTC))
    limiter, engine = await _build_limiter(clock)
    try:
        assert await limiter.allow("bucket", 1) is True
        assert await limiter.allow("bucket", 1) is False
        clock.advance(seconds=2)
        assert await limiter.allow("bucket", 1) is True
    finally:
        await limiter.aclose()
        await engine.dispose()


async def test_zero_limit_disables_rate_limiting() -> None:
    limiter, engine = await _build_limiter()
    try:
        for _ in range(5):
            assert await limiter.allow("bucket", 0) is True
    finally:
        await limiter.aclose()
        await engine.dispose()


async def test_database_errors_are_mapped_to_data_store_error() -> None:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    limiter = SqlRateLimiter(engine=engine)
    try:
        with pytest.raises(DataStoreError):
            await limiter.allow("bucket", 10)
    finally:
        await limiter.aclose()
        await engine.dispose()


def test_rate_limiter_requires_database_url_or_engine() -> None:
    with pytest.raises(DataStoreError):
        SqlRateLimiter()
