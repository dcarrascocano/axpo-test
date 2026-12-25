"""Tests for the SQL-backed distributed refresh lock."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.exceptions import DataStoreError
from app.models import Base
from app.services.refresh_lock import SqlRefreshLock


async def _build_lock() -> tuple[SqlRefreshLock, AsyncEngine]:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return SqlRefreshLock(engine=engine), engine


@pytest.fixture
async def sql_lock() -> AsyncIterator[SqlRefreshLock]:
    lock, engine = await _build_lock()
    try:
        yield lock
    finally:
        await lock.aclose()
        await engine.dispose()


async def test_acquire_is_exclusive_and_release_allows_next_owner(
    sql_lock: SqlRefreshLock,
) -> None:
    assert await sql_lock.acquire("weather-refresh", "worker-a", 60) is True
    assert await sql_lock.acquire("weather-refresh", "worker-b", 60) is False

    await sql_lock.release("weather-refresh", "worker-b")
    assert await sql_lock.acquire("weather-refresh", "worker-c", 60) is False

    await sql_lock.release("weather-refresh", "worker-a")
    assert await sql_lock.acquire("weather-refresh", "worker-b", 60) is True


async def test_expired_lock_can_be_stolen_by_another_worker(
    sql_lock: SqlRefreshLock,
) -> None:
    assert await sql_lock.acquire("weather-refresh", "worker-a", 0) is True
    assert await sql_lock.acquire("weather-refresh", "worker-b", 60) is True
    assert await sql_lock.acquire("weather-refresh", "worker-c", 60) is False

    await sql_lock.release("weather-refresh", "worker-a")
    assert await sql_lock.acquire("weather-refresh", "worker-c", 60) is False


async def test_database_errors_are_mapped_to_data_store_error() -> None:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    lock = SqlRefreshLock(engine=engine)
    try:
        with pytest.raises(DataStoreError):
            await lock.acquire("weather-refresh", "worker-a", 60)
        with pytest.raises(DataStoreError):
            await lock.release("weather-refresh", "worker-a")
    finally:
        await lock.aclose()
        await engine.dispose()


def test_lock_requires_database_url_or_engine() -> None:
    with pytest.raises(DataStoreError):
        SqlRefreshLock()
