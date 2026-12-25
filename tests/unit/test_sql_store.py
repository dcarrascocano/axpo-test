"""Tests for the async SQLAlchemy DataStore implementation."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.exceptions import DataStoreError
from app.domain.aggregation import WeatherSample
from app.domain.mapping import StationDataset
from app.domain.timezones import parse_iso_datetime
from app.models.weather_block import Base
from app.services.cache import CacheEntry
from app.services.sql_store import SqlDataStore


def _build_entry(
    station_id: str = "89064",
    station_name: str = "JUAN CARLOS I",
    temperature: float = -1.4,
) -> CacheEntry:
    sample = WeatherSample(
        datetime=parse_iso_datetime("2026-10-25T02:10:00+02:00"),
        temperature=temperature,
        pressure=987.2,
        wind_speed=6.1,
    )
    return CacheEntry(
        dataset=StationDataset(
            station_id=station_id,
            station=station_name,
            samples=(sample,),
        ),
        fetched_at=datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
    )


async def _build_test_store() -> tuple[SqlDataStore, AsyncEngine]:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return SqlDataStore(engine=engine), engine


@pytest.fixture
async def sql_store() -> AsyncIterator[SqlDataStore]:
    store, engine = await _build_test_store()
    try:
        yield store
    finally:
        await store.aclose()
        await engine.dispose()


async def test_set_and_get_roundtrip_preserves_dataset(sql_store: SqlDataStore) -> None:
    local_day = date(2026, 10, 25)
    entry = _build_entry()

    await sql_store.set("89064", local_day, entry)
    loaded_entry = await sql_store.get("89064", local_day)

    assert loaded_entry is not None
    assert loaded_entry.fetched_at == entry.fetched_at
    assert loaded_entry.dataset == entry.dataset


async def test_set_upserts_existing_block(sql_store: SqlDataStore) -> None:
    local_day = date(2026, 7, 1)
    await sql_store.set("89064", local_day, _build_entry(temperature=1.0))
    await sql_store.set("89064", local_day, _build_entry(temperature=2.0))

    loaded_entry = await sql_store.get("89064", local_day)

    assert loaded_entry is not None
    assert loaded_entry.dataset.samples[0].temperature == 2.0


async def test_get_returns_none_for_missing_block(sql_store: SqlDataStore) -> None:
    assert await sql_store.get("89070", date(2026, 7, 1)) is None


async def test_clear_removes_all_blocks(sql_store: SqlDataStore) -> None:
    await sql_store.set("89064", date(2026, 7, 1), _build_entry())
    await sql_store.set("89070", date(2026, 7, 1), _build_entry("89070", "BASE"))

    await sql_store.clear()

    assert await sql_store.get("89064", date(2026, 7, 1)) is None
    assert await sql_store.get("89070", date(2026, 7, 1)) is None


async def test_corrupted_payload_is_ignored_as_cache_miss() -> None:
    sql_store, engine = await _build_test_store()
    try:
        local_day = date(2026, 7, 1)
        await sql_store.set("89064", local_day, _build_entry())
        async with engine.begin() as connection:
            await connection.execute(
                text("UPDATE weather_blocks SET samples_payload = '{}'")
            )

        assert await sql_store.get("89064", local_day) is None
    finally:
        await sql_store.aclose()
        await engine.dispose()


async def test_database_errors_are_mapped_to_data_store_error() -> None:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    store = SqlDataStore(engine=engine)
    try:
        with pytest.raises(DataStoreError):
            await store.get("89064", date(2026, 7, 1))
    finally:
        await store.aclose()
        await engine.dispose()


def test_store_requires_database_url_or_engine() -> None:
    with pytest.raises(DataStoreError):
        SqlDataStore()
