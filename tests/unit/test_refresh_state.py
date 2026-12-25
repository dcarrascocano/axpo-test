"""Tests for shared SQL refresh state persistence."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.exceptions import DataStoreError
from app.models import Base
from app.services.refresh_state import SqlRefreshState


async def _build_state_store():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return SqlRefreshState(engine=engine), engine


async def test_get_returns_none_when_no_state_exists() -> None:
    state_store, engine = await _build_state_store()
    try:
        assert await state_store.get_last_successful_refresh("weather-refresh") is None
    finally:
        await state_store.aclose()
        await engine.dispose()


async def test_set_and_get_roundtrip_and_update_timestamp() -> None:
    state_store, engine = await _build_state_store()
    first_moment = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    try:
        await state_store.set_last_successful_refresh(
            "weather-refresh", first_moment
        )
        assert (
            await state_store.get_last_successful_refresh("weather-refresh")
            == first_moment
        )

        second_moment = first_moment + timedelta(hours=1)
        await state_store.set_last_successful_refresh(
            "weather-refresh", second_moment
        )
        assert (
            await state_store.get_last_successful_refresh("weather-refresh")
            == second_moment
        )
    finally:
        await state_store.aclose()
        await engine.dispose()


async def test_database_errors_are_mapped_to_data_store_error() -> None:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    state_store = SqlRefreshState(engine=engine)
    try:
        with pytest.raises(DataStoreError):
            await state_store.get_last_successful_refresh("weather-refresh")
        with pytest.raises(DataStoreError):
            await state_store.set_last_successful_refresh(
                "weather-refresh", datetime(2026, 7, 1, tzinfo=UTC)
            )
    finally:
        await state_store.aclose()
        await engine.dispose()


def test_state_store_requires_database_url_or_engine() -> None:
    with pytest.raises(DataStoreError):
        SqlRefreshState()
