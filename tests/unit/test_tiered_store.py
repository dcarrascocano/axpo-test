"""Tests for the two-tier memory + SQL DataStore."""

from __future__ import annotations

from datetime import UTC, date, datetime

from app.core.exceptions import DataStoreError
from app.domain.mapping import StationDataset
from app.services.cache import CacheEntry, DataStore
from app.services.tiered_store import TieredDataStore


class FakeDataStore(DataStore):
    """In-memory double tracking calls and optionally failing."""

    def __init__(self, *, fail: bool = False) -> None:
        self.entries: dict[tuple[str, date], CacheEntry] = {}
        self.fail = fail
        self.closed = False
        self.clear_called = False

    async def get(self, station_id: str, local_day: date) -> CacheEntry | None:
        if self.fail:
            raise DataStoreError()
        return self.entries.get((station_id, local_day))

    async def set(
        self, station_id: str, local_day: date, cache_entry: CacheEntry
    ) -> None:
        if self.fail:
            raise DataStoreError()
        self.entries[(station_id, local_day)] = cache_entry

    async def clear(self) -> None:
        self.clear_called = True
        if self.fail:
            raise DataStoreError()
        self.entries.clear()

    async def aclose(self) -> None:
        self.closed = True


def _entry(temperature: float = 1.0) -> CacheEntry:
    dataset = StationDataset(
        station_id="89064",
        station="BASE",
        samples=(),
    )
    return CacheEntry(
        dataset=dataset,
        fetched_at=datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
    )


async def test_get_returns_memory_hit_without_reading_backup() -> None:
    memory = FakeDataStore()
    backup = FakeDataStore()
    store = TieredDataStore(memory, backup)
    local_day = date(2026, 7, 1)
    entry = _entry()
    await memory.set("89064", local_day, entry)

    result = await store.get("89064", local_day)

    assert result is entry
    assert backup.entries == {}


async def test_get_restores_memory_from_backup_on_miss() -> None:
    memory = FakeDataStore()
    backup = FakeDataStore()
    store = TieredDataStore(memory, backup)
    local_day = date(2026, 7, 1)
    entry = _entry()
    await backup.set("89064", local_day, entry)

    result = await store.get("89064", local_day)

    assert result is entry
    assert memory.entries[("89064", local_day)] is entry


async def test_set_writes_through_to_memory_and_backup() -> None:
    memory = FakeDataStore()
    backup = FakeDataStore()
    store = TieredDataStore(memory, backup)
    local_day = date(2026, 7, 1)
    entry = _entry(2.0)

    await store.set("89064", local_day, entry)

    assert memory.entries[("89064", local_day)] is entry
    assert backup.entries[("89064", local_day)] is entry


async def test_backup_failures_do_not_break_memory_operations() -> None:
    memory = FakeDataStore()
    backup = FakeDataStore(fail=True)
    store = TieredDataStore(memory, backup)
    local_day = date(2026, 7, 1)
    entry = _entry()

    await store.set("89064", local_day, entry)
    result = await store.get("89064", local_day)
    await store.clear()

    assert result is entry
    assert memory.entries == {}
    assert backup.clear_called is True


async def test_clear_and_aclose_delegate_to_both_stores() -> None:
    memory = FakeDataStore()
    backup = FakeDataStore()
    store = TieredDataStore(memory, backup)
    local_day = date(2026, 7, 1)
    await store.set("89064", local_day, _entry())

    await store.clear()
    await store.aclose()

    assert memory.entries == {}
    assert backup.entries == {}
    assert memory.closed is True
    assert backup.closed is True
