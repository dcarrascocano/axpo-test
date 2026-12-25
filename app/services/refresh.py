"""Background scheduler that refreshes recent AEMET blocks daily."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum

from app.core.exceptions import AemetError, DataStoreError
from app.core.logging import get_logger
from app.domain.timezones import MADRID, UTC
from app.services.cache import WeatherCache
from app.services.refresh_lock import LockManager
from app.services.refresh_state import RefreshStateStore

logger = get_logger(__name__)
_REFRESH_LOCK_NAME = "weather-refresh"


class RefreshCycleStatus(StrEnum):
    """Outcome of one refresh cycle attempt."""

    COMPLETED = "completed"
    SKIPPED = "skipped"
    LOCK_ERROR = "lock_error"


@dataclass(frozen=True, slots=True)
class RefreshCycleResult:
    """Summary returned by one refresh cycle attempt."""

    status: RefreshCycleStatus
    refreshed_blocks: int
    failed_blocks: int
    lookback_days: int
    station_ids: tuple[str, ...]


class WeatherRefreshScheduler:
    """Warm the cache on startup and refresh recent local days every day."""

    def __init__(
        self,
        weather_cache: WeatherCache,
        station_ids: Sequence[str],
        lookback_days: int,
        refresh_hour_local: int,
        clock: Callable[[], datetime] | None = None,
        refresh_lock: LockManager | None = None,
        lock_ttl_seconds: int = 900,
        min_interval_seconds: int = 3600,
        state_store: RefreshStateStore | None = None,
    ) -> None:
        self._weather_cache = weather_cache
        self._station_ids = tuple(station_ids)
        self._lookback_days = lookback_days
        self._refresh_hour_local = refresh_hour_local
        self._clock = clock or (lambda: datetime.now(UTC))
        self._refresh_lock = refresh_lock
        self._lock_ttl_seconds = lock_ttl_seconds
        self._min_interval_seconds = max(0, min_interval_seconds)
        self._state_store = state_store
        self._last_successful_refresh_at: datetime | None = None
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def _current_time(self) -> datetime:
        current_time = self._clock()
        if current_time.tzinfo is None:
            return current_time.replace(tzinfo=UTC)
        return current_time.astimezone(UTC)

    def _recent_local_days(self) -> list[date]:
        """Return lookback days ending today (Europe/Madrid), oldest first."""
        today = self._current_time().astimezone(MADRID).date()
        return [
            today - timedelta(days=offset)
            for offset in range(self._lookback_days - 1, -1, -1)
        ]

    def next_run_at(self, current_time: datetime) -> datetime:
        """Compute the next scheduled run at the configured local Madrid hour."""
        local_now = current_time.astimezone(MADRID)
        today_candidate = datetime.combine(
            local_now.date(),
            time(hour=self._refresh_hour_local),
            tzinfo=MADRID,
        )
        if today_candidate.astimezone(UTC) > local_now.astimezone(UTC):
            return today_candidate
        next_local_date = local_now.date() + timedelta(days=1)
        return datetime.combine(
            next_local_date,
            time(hour=self._refresh_hour_local),
            tzinfo=MADRID,
        )

    async def _run_refresh_cycle(self) -> tuple[int, int]:
        """Refresh every configured station and recent local day sequentially."""
        local_days = self._recent_local_days()
        refreshed_blocks = 0
        failed_blocks = 0
        for station_id in self._station_ids:
            for local_day in local_days:
                try:
                    await self._weather_cache.refresh_day(station_id, local_day)
                    refreshed_blocks += 1
                except AemetError as aemet_error:
                    failed_blocks += 1
                    logger.warning(
                        "Refresh failed station=%s day=%s: %s",
                        station_id,
                        local_day,
                        aemet_error,
                    )
                except Exception:
                    failed_blocks += 1
                    logger.exception(
                        "Unexpected refresh failure station=%s day=%s",
                        station_id,
                        local_day,
                    )
        logger.info(
            "Refresh cycle finished refreshed=%s failed=%s lookback_days=%s",
            refreshed_blocks,
            failed_blocks,
            self._lookback_days,
        )
        return refreshed_blocks, failed_blocks

    def _build_result(
        self,
        status: RefreshCycleStatus,
        refreshed_blocks: int = 0,
        failed_blocks: int = 0,
    ) -> RefreshCycleResult:
        """Build the public result summary for one cycle attempt."""
        return RefreshCycleResult(
            status=status,
            refreshed_blocks=refreshed_blocks,
            failed_blocks=failed_blocks,
            lookback_days=self._lookback_days,
            station_ids=self._station_ids,
        )

    async def _record_successful_refresh(self, moment: datetime) -> None:
        """Store the successful refresh timestamp locally and in shared SQL."""
        self._last_successful_refresh_at = moment
        if self._state_store is None:
            return
        try:
            await self._state_store.set_last_successful_refresh(
                _REFRESH_LOCK_NAME, moment
            )
        except DataStoreError as state_error:
            logger.warning(
                "Could not persist shared refresh state (%s); using local timestamp",
                state_error,
            )

    async def _completed_result(
        self, refreshed_blocks: int, failed_blocks: int
    ) -> RefreshCycleResult:
        """Record the last successful refresh time and build a completed result."""
        if refreshed_blocks > 0:
            await self._record_successful_refresh(self._current_time())
        return self._build_result(
            RefreshCycleStatus.COMPLETED,
            refreshed_blocks,
            failed_blocks,
        )

    async def _last_successful_refresh_time(self) -> datetime | None:
        """Read shared state when available, falling back to local state."""
        if self._state_store is not None:
            try:
                shared_timestamp = await self._state_store.get_last_successful_refresh(
                    _REFRESH_LOCK_NAME
                )
            except DataStoreError as state_error:
                logger.warning(
                    "Could not read shared refresh state (%s); using local timestamp",
                    state_error,
                )
            else:
                if shared_timestamp is not None:
                    self._last_successful_refresh_at = shared_timestamp
                    return shared_timestamp
        return self._last_successful_refresh_at

    async def _is_recent_refresh_too_close(self) -> bool:
        """Return True when the last successful cycle is within the cooldown."""
        if self._min_interval_seconds <= 0:
            return False
        last_successful_refresh = await self._last_successful_refresh_time()
        if last_successful_refresh is None:
            return False
        elapsed_seconds = (
            self._current_time() - last_successful_refresh
        ).total_seconds()
        return elapsed_seconds < self._min_interval_seconds

    async def refresh_once(
        self, *, respect_cooldown: bool = False
    ) -> RefreshCycleResult:
        """Run one refresh cycle guarded by a distributed lock when configured."""
        if respect_cooldown and await self._is_recent_refresh_too_close():
            logger.info(
                "Scheduled refresh skipped: last successful refresh was less than %ss ago",
                self._min_interval_seconds,
            )
            return self._build_result(RefreshCycleStatus.SKIPPED)
        if self._refresh_lock is None:
            refreshed_blocks, failed_blocks = await self._run_refresh_cycle()
            return await self._completed_result(refreshed_blocks, failed_blocks)
        owner_token = uuid.uuid4().hex
        try:
            acquired = await self._refresh_lock.acquire(
                _REFRESH_LOCK_NAME,
                owner_token,
                self._lock_ttl_seconds,
            )
        except DataStoreError as lock_error:
            logger.warning(
                "Refresh lock acquire failed (%s); skipping cycle", lock_error
            )
            return self._build_result(RefreshCycleStatus.LOCK_ERROR)
        if not acquired:
            logger.info("Refresh cycle skipped: another worker holds the lock")
            return self._build_result(RefreshCycleStatus.SKIPPED)
        try:
            refreshed_blocks, failed_blocks = await self._run_refresh_cycle()
        finally:
            try:
                await self._refresh_lock.release(_REFRESH_LOCK_NAME, owner_token)
            except DataStoreError as lock_error:
                logger.warning("Refresh lock release failed: %s", lock_error)
        return await self._completed_result(refreshed_blocks, failed_blocks)

    async def run_forever(self, *, warmup: bool = True) -> None:
        """Optionally warm up then run refresh cycles at the daily local hour."""
        if warmup:
            await self.refresh_once(respect_cooldown=True)
        while not self._stop_event.is_set():
            current_time = self._current_time()
            next_run = self.next_run_at(current_time)
            delay_seconds = max(
                0.0,
                (
                    next_run.astimezone(UTC) - current_time.astimezone(UTC)
                ).total_seconds(),
            )
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=delay_seconds,
                )
            except TimeoutError:
                await self.refresh_once(respect_cooldown=True)

    def start(self) -> None:
        """Start the background scheduler task (idempotent)."""
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(
                self.run_forever(),
                name="weather-refresh",
            )

    async def stop(self) -> None:
        """Signal the scheduler to stop and wait briefly for the task."""
        self._stop_event.set()
        if self._task is None:
            return
        try:
            await asyncio.wait_for(self._task, timeout=5.0)
        except TimeoutError:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        finally:
            self._task = None
