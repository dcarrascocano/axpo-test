"""Fast-access block store and single-flight cache for weather data."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import partial

from app.core.exceptions import AemetError, StationNotFoundError
from app.core.logging import get_logger
from app.domain.aggregation import WeatherSample
from app.domain.mapping import StationDataset, map_aemet_records
from app.domain.timezones import MADRID, UTC, madrid_day_start, next_madrid_day_start
from app.services.aemet_client import AemetClient

logger = get_logger(__name__)

BlockKey = tuple[str, date]
WindowKey = tuple[str, date, date]


@dataclass(frozen=True, slots=True)
class CacheEntry:
    """Cached dataset for one station and one local day block."""

    dataset: StationDataset
    fetched_at: datetime


class DataStore(ABC):
    """Abstract fast-access storage for station/day blocks."""

    @abstractmethod
    async def get(self, station_id: str, local_day: date) -> CacheEntry | None:
        """Return a cached block or None."""

    @abstractmethod
    async def set(
        self, station_id: str, local_day: date, cache_entry: CacheEntry
    ) -> None:
        """Store a block."""

    @abstractmethod
    async def clear(self) -> None:
        """Remove every stored block."""

    async def aclose(self) -> None:
        """Release resources held by the store; in-memory needs no cleanup."""


class InMemoryDataStore(DataStore):
    """Bounded LRU in-memory store (runtime state only, nothing versioned)."""

    def __init__(self, max_entries: int = 5000) -> None:
        self._max_entries = max_entries
        self._entries: OrderedDict[BlockKey, CacheEntry] = OrderedDict()

    async def get(self, station_id: str, local_day: date) -> CacheEntry | None:
        block_key = (station_id, local_day)
        cache_entry = self._entries.get(block_key)
        if cache_entry is not None:
            self._entries.move_to_end(block_key)
        return cache_entry

    async def set(
        self, station_id: str, local_day: date, cache_entry: CacheEntry
    ) -> None:
        block_key = (station_id, local_day)
        self._entries[block_key] = cache_entry
        self._entries.move_to_end(block_key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    async def clear(self) -> None:
        self._entries.clear()


class WeatherCache:
    """Block cache keyed by (station, local day) with TTL and single-flight."""

    def __init__(
        self,
        data_store: DataStore,
        aemet_client: AemetClient,
        ttl_seconds: int,
        clock: Callable[[], datetime] | None = None,
        batch_max_days: int = 30,
        immutable_after_days: int = 2,
    ) -> None:
        self._data_store = data_store
        self._aemet_client = aemet_client
        self._ttl_seconds = ttl_seconds
        self._clock = clock or (lambda: datetime.now(UTC))
        self._batch_max_days = max(1, batch_max_days)
        self._immutable_after_days = max(0, immutable_after_days)
        self._inflight: dict[BlockKey, asyncio.Task[CacheEntry]] = {}
        self._inflight_windows: dict[
            WindowKey, asyncio.Task[dict[date, CacheEntry]]
        ] = {}

    def _now(self) -> datetime:
        current_time = self._clock()
        if current_time.tzinfo is None:
            return current_time.replace(tzinfo=UTC)
        return current_time.astimezone(UTC)

    def _is_expired(self, cache_entry: CacheEntry, local_day: date) -> bool:
        """Apply TTL except for non-empty blocks older than the safety window."""
        current_time = self._now()
        today_in_madrid = current_time.astimezone(MADRID).date()
        immutable_before_day = today_in_madrid - timedelta(
            days=self._immutable_after_days
        )
        is_old_non_empty_block = (
            local_day < immutable_before_day
            and bool(cache_entry.dataset.samples)
        )
        if is_old_non_empty_block:
            return False
        return current_time >= cache_entry.fetched_at + timedelta(
            seconds=self._ttl_seconds
        )

    def _block_bounds(self, local_day: date) -> tuple[datetime, datetime]:
        """Return UTC bounds [start, end) for a local Madrid calendar day."""
        local_start = datetime.combine(local_day, time.min, tzinfo=MADRID)
        local_end = next_madrid_day_start(local_start)
        return local_start.astimezone(UTC), local_end.astimezone(UTC)

    async def _fetch_block(
        self, station_id: str, local_day: date
    ) -> StationDataset:
        """Fetch, map and trim one local-day block from AEMET."""
        start_utc, end_utc = self._block_bounds(local_day)
        try:
            raw_records = await self._aemet_client.fetch_station_data(
                station_id,
                start_utc,
                end_utc,
            )
        except StationNotFoundError:
            logger.warning(
                "No AEMET data for station %s on %s; caching an empty block",
                station_id,
                local_day,
            )
            return StationDataset(
                station_id=station_id,
                station=station_id,
                samples=(),
            )

        mapped_dataset = map_aemet_records(raw_records, station_id)
        samples = tuple(
            sample
            for sample in mapped_dataset.samples
            if start_utc <= sample.datetime.astimezone(UTC) < end_utc
        )
        logger.info(
            "Fetched AEMET block station=%s day=%s samples=%s",
            station_id,
            local_day,
            len(samples),
        )
        return StationDataset(
            station_id=station_id,
            station=mapped_dataset.station,
            samples=samples,
        )

    async def _fetch_and_store(
        self, station_id: str, local_day: date
    ) -> CacheEntry:
        """Fetch a block and persist it in the store."""
        fetched_dataset = await self._fetch_block(station_id, local_day)
        cache_entry = CacheEntry(
            dataset=fetched_dataset,
            fetched_at=self._now(),
        )
        await self._data_store.set(station_id, local_day, cache_entry)
        return cache_entry

    def _cleanup_inflight(
        self, block_key: BlockKey, finished_task: asyncio.Task[CacheEntry]
    ) -> None:
        """Remove a finished single-flight task."""
        if self._inflight.get(block_key) is finished_task:
            self._inflight.pop(block_key, None)

    async def _join_or_start(
        self, station_id: str, local_day: date
    ) -> CacheEntry:
        """Deduplicate concurrent fetches for the same (station, day) block."""
        block_key = (station_id, local_day)
        inflight_task = self._inflight.get(block_key)
        if inflight_task is None or inflight_task.done():
            inflight_task = asyncio.create_task(
                self._fetch_and_store(station_id, local_day)
            )
            self._inflight[block_key] = inflight_task
            inflight_task.add_done_callback(
                partial(self._cleanup_inflight, block_key)
            )
        return await asyncio.shield(inflight_task)

    async def get_or_fetch(
        self, station_id: str, local_day: date
    ) -> CacheEntry:
        """Return a fresh cached block, fetching with stale-if-error fallback."""
        cached_entry = await self._data_store.get(station_id, local_day)
        if cached_entry is not None and not self._is_expired(cached_entry, local_day):
            return cached_entry

        try:
            return await self._join_or_start(station_id, local_day)
        except AemetError as aemet_error:
            if cached_entry is not None:
                logger.warning(
                    "AEMET failed for station=%s day=%s (%s); serving stale cache block",
                    station_id,
                    local_day,
                    aemet_error,
                )
                return cached_entry
            raise

    async def refresh_day(
        self, station_id: str, local_day: date
    ) -> CacheEntry:
        """Force a block refresh (used by the daily background updater)."""
        return await self._join_or_start(station_id, local_day)

    def _cleanup_inflight_window(
        self,
        window_key: WindowKey,
        finished_task: asyncio.Task[dict[date, CacheEntry]],
    ) -> None:
        """Remove a finished window single-flight task."""
        if self._inflight_windows.get(window_key) is finished_task:
            self._inflight_windows.pop(window_key, None)

    async def _fetch_window_and_store(
        self, station_id: str, local_days: tuple[date, ...]
    ) -> dict[date, CacheEntry]:
        """Fetch one AEMET range and split samples into daily cache blocks."""
        first_day, last_day = local_days[0], local_days[-1]
        start_utc = self._block_bounds(first_day)[0]
        end_utc = self._block_bounds(last_day)[1]
        try:
            raw_records = await self._aemet_client.fetch_station_data(
                station_id,
                start_utc,
                end_utc,
            )
        except StationNotFoundError:
            logger.warning(
                "No AEMET data for station %s range %s..%s; caching empty blocks",
                station_id,
                first_day,
                last_day,
            )
            fetched_at = self._now()
            empty_entries: dict[date, CacheEntry] = {}
            for local_day in local_days:
                cache_entry = CacheEntry(
                    dataset=StationDataset(
                        station_id=station_id,
                        station=station_id,
                        samples=(),
                    ),
                    fetched_at=fetched_at,
                )
                await self._data_store.set(station_id, local_day, cache_entry)
                empty_entries[local_day] = cache_entry
            return empty_entries

        mapped_dataset = map_aemet_records(raw_records, station_id)
        samples_by_day: dict[date, list[WeatherSample]] = {
            local_day: [] for local_day in local_days
        }
        for sample in mapped_dataset.samples:
            sample_utc = sample.datetime.astimezone(UTC)
            if not (start_utc <= sample_utc < end_utc):
                continue
            sample_day = sample.datetime.astimezone(MADRID).date()
            if sample_day in samples_by_day:
                samples_by_day[sample_day].append(sample)

        fetched_at = self._now()
        entries_by_day: dict[date, CacheEntry] = {}
        for local_day in local_days:
            day_samples = tuple(samples_by_day[local_day])
            cache_entry = CacheEntry(
                dataset=StationDataset(
                    station_id=station_id,
                    station=mapped_dataset.station,
                    samples=day_samples,
                ),
                fetched_at=fetched_at,
            )
            await self._data_store.set(station_id, local_day, cache_entry)
            entries_by_day[local_day] = cache_entry
        logger.info(
            "Fetched AEMET window station=%s days=%s..%s samples=%s",
            station_id,
            first_day,
            last_day,
            len(mapped_dataset.samples),
        )
        return entries_by_day

    async def _get_or_fetch_window(
        self, station_id: str, local_days: tuple[date, ...]
    ) -> dict[date, CacheEntry]:
        """Deduplicate concurrent fetches for the same station/day window."""
        window_key: WindowKey = (station_id, local_days[0], local_days[-1])
        window_task = self._inflight_windows.get(window_key)
        if window_task is None or window_task.done():
            window_task = asyncio.create_task(
                self._fetch_window_and_store(station_id, local_days)
            )
            self._inflight_windows[window_key] = window_task
            window_task.add_done_callback(
                partial(self._cleanup_inflight_window, window_key)
            )
        return await asyncio.shield(window_task)

    def _split_missing_days_into_chunks(
        self, missing_days: list[date]
    ) -> list[tuple[date, ...]]:
        """Group consecutive missing days into windows capped by batch_max_days."""
        chunks: list[tuple[date, ...]] = []
        current_chunk: list[date] = []
        for local_day in missing_days:
            is_consecutive = (
                bool(current_chunk)
                and (local_day - current_chunk[-1]).days == 1
            )
            if current_chunk and (
                not is_consecutive or len(current_chunk) >= self._batch_max_days
            ):
                chunks.append(tuple(current_chunk))
                current_chunk = []
            current_chunk.append(local_day)
        if current_chunk:
            chunks.append(tuple(current_chunk))
        return chunks

    def _all_local_days(self, first_day: date, last_day: date) -> list[date]:
        """Return every local day between first_day and last_day inclusive."""
        return [
            first_day + timedelta(days=offset)
            for offset in range((last_day - first_day).days + 1)
        ]

    async def _resolve_day_entries(
        self,
        station_id: str,
        all_days: list[date],
        *,
        force_refresh: bool,
    ) -> dict[date, CacheEntry]:
        """Use fresh cache entries and batch-fetch missing/expired day runs."""
        entries_by_day: dict[date, CacheEntry] = {}
        stale_entries: dict[date, CacheEntry] = {}
        missing_days: list[date] = []
        for local_day in all_days:
            if force_refresh:
                missing_days.append(local_day)
                continue
            cached_entry = await self._data_store.get(station_id, local_day)
            if cached_entry is not None and not self._is_expired(
                cached_entry, local_day
            ):
                entries_by_day[local_day] = cached_entry
                continue
            if cached_entry is not None:
                stale_entries[local_day] = cached_entry
            missing_days.append(local_day)

        for chunk_days in self._split_missing_days_into_chunks(missing_days):
            try:
                fetched_entries = await self._get_or_fetch_window(
                    station_id, chunk_days
                )
            except AemetError as aemet_error:
                can_serve_stale = not force_refresh and all(
                    local_day in stale_entries for local_day in chunk_days
                )
                if not can_serve_stale:
                    # Re-raise the original AEMET error preserving its traceback.
                    raise
                logger.warning(
                    "AEMET failed for station=%s days=%s..%s (%s); serving stale blocks",
                    station_id,
                    chunk_days[0],
                    chunk_days[-1],
                    aemet_error,
                )
                fetched_entries = {
                    local_day: stale_entries[local_day]
                    for local_day in chunk_days
                }
            entries_by_day.update(fetched_entries)
        return entries_by_day

    async def get_range(
        self,
        station_id: str,
        start: datetime,
        end: datetime,
        *,
        force_refresh: bool = False,
    ) -> StationDataset:
        """Assemble a station series across all overlapping local days."""
        start_utc = start.astimezone(UTC)
        end_utc = end.astimezone(UTC)
        if start_utc >= end_utc:
            return StationDataset(
                station_id=station_id,
                station=station_id,
                samples=(),
            )

        first_local_day = madrid_day_start(start_utc).date()
        last_local_day = madrid_day_start(end_utc - timedelta(microseconds=1)).date()
        all_days = self._all_local_days(first_local_day, last_local_day)
        entries_by_day = await self._resolve_day_entries(
            station_id,
            all_days,
            force_refresh=force_refresh,
        )
        fetched_datasets = [entries_by_day[day].dataset for day in all_days]
        station_name = next(
            (
                dataset.station
                for dataset in fetched_datasets
                if dataset.station != station_id
            ),
            station_id,
        )
        combined_samples = [
            sample
            for dataset in fetched_datasets
            for sample in dataset.samples
        ]
        combined_samples.sort(key=lambda sample: sample.datetime.astimezone(UTC))
        return StationDataset(
            station_id=station_id,
            station=station_name,
            samples=tuple(combined_samples),
        )
