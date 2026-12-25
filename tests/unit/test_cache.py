"""Tests for block cache, TTL, single-flight and stale-if-error behavior."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest

from app.core.exceptions import AemetUnavailableError, StationNotFoundError
from app.domain.mapping import StationDataset
from app.domain.timezones import MADRID, parse_iso_datetime
from app.services.cache import CacheEntry, InMemoryDataStore, WeatherCache


class MutableClock:
    """Controllable UTC clock for cache expiration tests."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now = self.now + timedelta(**kwargs)


class FakeAemetClient:
    """Minimal async AEMET client double for cache tests."""

    def __init__(self, delay_seconds: float = 0.0) -> None:
        self.calls: list[tuple[str, datetime, datetime]] = []
        self.delay_seconds = delay_seconds
        self.error_to_raise: Exception | None = None

    async def fetch_station_data(
        self, station_id: str, start: datetime, end: datetime
    ) -> list[object]:
        self.calls.append((station_id, start, end))
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        if self.error_to_raise is not None:
            raise self.error_to_raise
        first_local_day = start.astimezone(MADRID).date()
        last_local_day = (end - timedelta(microseconds=1)).astimezone(MADRID).date()
        records: list[object] = []
        local_day = first_local_day
        while local_day <= last_local_day:
            sample_time = datetime.combine(
                local_day,
                datetime.min.time(),
                tzinfo=MADRID,
            ) + timedelta(minutes=10)
            records.append(
                {
                    "nombre": f"STATION {station_id}",
                    "fhora": sample_time.astimezone(UTC).isoformat(),
                    "temp": "5,0",
                    "pres": "1000",
                    "vel": "2.0",
                }
            )
            local_day += timedelta(days=1)
        return records


def _build_cache(
    ttl_seconds: int = 1800,
    delay_seconds: float = 0.0,
    batch_max_days: int = 30,
    immutable_after_days: int = 2,
) -> tuple[WeatherCache, FakeAemetClient, MutableClock]:
    client = FakeAemetClient(delay_seconds=delay_seconds)
    clock = MutableClock(datetime(2026, 7, 1, 12, 0, tzinfo=UTC))
    cache = WeatherCache(
        InMemoryDataStore(max_entries=100),
        client,
        ttl_seconds=ttl_seconds,
        clock=clock,
        batch_max_days=batch_max_days,
        immutable_after_days=immutable_after_days,
    )
    return cache, client, clock


async def test_get_or_fetch_uses_cache_for_repeated_calls() -> None:
    cache, client, _ = _build_cache()
    local_day = date(2026, 7, 1)

    first_entry = await cache.get_or_fetch("89064", local_day)
    second_entry = await cache.get_or_fetch("89064", local_day)

    assert first_entry is second_entry
    assert len(client.calls) == 1
    assert first_entry.dataset.station == "STATION 89064"
    assert len(first_entry.dataset.samples) == 1


async def test_closed_old_past_day_is_immutable_even_after_clock_advances() -> None:
    cache, client, clock = _build_cache(ttl_seconds=1)
    past_day = date(2026, 6, 28)

    first_entry = await cache.get_or_fetch("89064", past_day)
    clock.advance(days=5)
    second_entry = await cache.get_or_fetch("89064", past_day)

    assert first_entry is second_entry
    assert len(client.calls) == 1


async def test_recent_past_day_is_not_immutable_and_expires_by_ttl() -> None:
    cache, client, clock = _build_cache(ttl_seconds=60)
    yesterday = date(2026, 6, 30)

    await cache.get_or_fetch("89064", yesterday)
    clock.advance(seconds=61)
    await cache.get_or_fetch("89064", yesterday)

    assert len(client.calls) == 2


async def test_old_empty_block_still_expires_by_ttl() -> None:
    cache, client, clock = _build_cache(ttl_seconds=60)
    old_day = date(2026, 6, 28)
    client.error_to_raise = StationNotFoundError()

    empty_entry = await cache.get_or_fetch("89064", old_day)
    assert empty_entry.dataset.samples == ()

    clock.advance(seconds=61)
    client.error_to_raise = None
    refreshed_entry = await cache.get_or_fetch("89064", old_day)

    assert len(client.calls) == 2
    assert len(refreshed_entry.dataset.samples) == 1


async def test_current_day_expires_after_ttl_and_refetches() -> None:
    cache, client, clock = _build_cache(ttl_seconds=60)
    local_day = date(2026, 7, 1)

    await cache.get_or_fetch("89064", local_day)
    clock.advance(seconds=30)
    await cache.get_or_fetch("89064", local_day)
    assert len(client.calls) == 1

    clock.advance(seconds=31)
    refreshed_entry = await cache.get_or_fetch("89064", local_day)
    assert len(client.calls) == 2
    assert refreshed_entry.fetched_at == clock.now


async def test_concurrent_requests_for_same_block_use_single_flight() -> None:
    cache, client, _ = _build_cache(delay_seconds=0.05)
    local_day = date(2026, 7, 1)

    entries = await asyncio.gather(
        *(cache.get_or_fetch("89064", local_day) for _ in range(5))
    )

    assert len(client.calls) == 1
    assert all(entry is entries[0] for entry in entries)


async def test_expired_block_serves_stale_data_when_aemet_fails() -> None:
    cache, client, clock = _build_cache(ttl_seconds=60)
    local_day = date(2026, 7, 1)
    original_entry = await cache.get_or_fetch("89064", local_day)

    clock.advance(seconds=61)
    client.error_to_raise = AemetUnavailableError()
    stale_entry = await cache.get_or_fetch("89064", local_day)

    assert stale_entry is original_entry
    assert len(client.calls) == 2


async def test_missing_block_propagates_aemet_error_when_no_cache_exists() -> None:
    cache, client, _ = _build_cache()
    client.error_to_raise = AemetUnavailableError()

    with pytest.raises(AemetUnavailableError):
        await cache.get_or_fetch("89064", date(2026, 7, 1))


async def test_station_not_found_is_cached_as_empty_block() -> None:
    cache, client, _ = _build_cache()
    client.error_to_raise = StationNotFoundError()
    local_day = date(2026, 7, 1)

    first_entry = await cache.get_or_fetch("89064", local_day)
    second_entry = await cache.get_or_fetch("89064", local_day)

    assert first_entry is second_entry
    assert first_entry.dataset.samples == ()
    assert len(client.calls) == 1


async def test_get_range_uses_local_day_bounds_across_dst_fall_back() -> None:
    cache, client, _ = _build_cache()
    start = parse_iso_datetime("2026-10-25T00:00:00")
    end = parse_iso_datetime("2026-10-26T00:00:00")

    dataset = await cache.get_range("89064", start, end)

    assert len(client.calls) == 1
    _, requested_start, requested_end = client.calls[0]
    assert requested_start == datetime(2026, 10, 24, 22, 0, tzinfo=UTC)
    assert requested_end == datetime(2026, 10, 25, 23, 0, tzinfo=UTC)
    assert requested_end - requested_start == timedelta(hours=25)
    assert len(dataset.samples) == 1


async def test_get_range_coalesces_consecutive_missing_days_into_one_window() -> None:
    cache, client, _ = _build_cache()
    start = parse_iso_datetime("2026-07-01T00:00:00")
    end = parse_iso_datetime("2026-07-06T00:00:00")

    dataset = await cache.get_range("89064", start, end)

    assert len(client.calls) == 1
    _, requested_start, requested_end = client.calls[0]
    assert requested_start == datetime(2026, 6, 30, 22, 0, tzinfo=UTC)
    assert requested_end == datetime(2026, 7, 5, 22, 0, tzinfo=UTC)
    assert len(dataset.samples) == 5


async def test_get_range_splits_long_missing_runs_by_batch_max_days() -> None:
    cache, client, _ = _build_cache(batch_max_days=2)
    start = parse_iso_datetime("2026-07-01T00:00:00")
    end = parse_iso_datetime("2026-07-06T00:00:00")

    dataset = await cache.get_range("89064", start, end)

    assert len(client.calls) == 3
    assert len(dataset.samples) == 5


async def test_get_range_reuses_fresh_cache_and_batches_only_missing_days() -> None:
    cache, client, _ = _build_cache()
    first_dataset = await cache.get_range(
        "89064",
        parse_iso_datetime("2026-07-01T00:00:00"),
        parse_iso_datetime("2026-07-03T00:00:00"),
    )
    assert len(first_dataset.samples) == 2
    assert len(client.calls) == 1

    dataset = await cache.get_range(
        "89064",
        parse_iso_datetime("2026-07-01T00:00:00"),
        parse_iso_datetime("2026-07-05T00:00:00"),
    )

    assert len(client.calls) == 2
    _, requested_start, requested_end = client.calls[1]
    assert requested_start == datetime(2026, 7, 2, 22, 0, tzinfo=UTC)
    assert requested_end == datetime(2026, 7, 4, 22, 0, tzinfo=UTC)
    assert len(dataset.samples) == 4


async def test_get_range_serves_stale_blocks_when_batch_window_fails() -> None:
    cache, client, _ = _build_cache(ttl_seconds=0)
    start = parse_iso_datetime("2026-07-01T00:00:00")
    end = parse_iso_datetime("2026-07-03T00:00:00")
    original_dataset = await cache.get_range("89064", start, end)

    client.error_to_raise = AemetUnavailableError()
    stale_dataset = await cache.get_range("89064", start, end)

    assert len(client.calls) == 2
    assert stale_dataset == original_dataset


async def test_get_range_missing_window_caches_empty_blocks_per_day() -> None:
    cache, client, _ = _build_cache()
    client.error_to_raise = StationNotFoundError()
    start = parse_iso_datetime("2026-07-01T00:00:00")
    end = parse_iso_datetime("2026-07-03T00:00:00")

    first_dataset = await cache.get_range("89064", start, end)
    second_dataset = await cache.get_range("89064", start, end)

    assert first_dataset.samples == ()
    assert second_dataset == first_dataset
    assert len(client.calls) == 1


async def test_get_range_batches_multi_day_window_and_sorts_samples() -> None:
    cache, client, _ = _build_cache()
    start = parse_iso_datetime("2026-07-01T23:50:00")
    end = parse_iso_datetime("2026-07-02T00:10:00")

    dataset = await cache.get_range("89064", start, end)

    assert len(client.calls) == 1
    assert len(dataset.samples) == 2
    sample_instants = [sample.datetime.astimezone(UTC) for sample in dataset.samples]
    assert sample_instants == sorted(sample_instants)


async def test_in_memory_store_evicts_least_recently_used_entries() -> None:
    store = InMemoryDataStore(max_entries=2)
    station_id = "89064"
    dataset = StationDataset(station_id=station_id, station="BASE", samples=())

    def build_entry(day_number: int) -> CacheEntry:
        fetched_at = datetime(2026, 7, day_number, tzinfo=UTC)
        return CacheEntry(dataset=dataset, fetched_at=fetched_at)

    first_day = date(2026, 7, 1)
    second_day = date(2026, 7, 2)
    third_day = date(2026, 7, 3)
    await store.set(station_id, first_day, build_entry(1))
    await store.set(station_id, second_day, build_entry(2))
    assert await store.get(station_id, first_day) is not None

    await store.set(station_id, third_day, build_entry(3))

    assert await store.get(station_id, second_day) is None
    assert await store.get(station_id, first_day) is not None
    assert await store.get(station_id, third_day) is not None

    await store.clear()
    assert await store.get(station_id, first_day) is None
