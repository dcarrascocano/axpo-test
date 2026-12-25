"""Tests for the daily background refresh scheduler."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta

from app.core.exceptions import AemetUnavailableError, DataStoreError
from app.domain.timezones import parse_iso_datetime
from app.services.refresh import RefreshCycleStatus, WeatherRefreshScheduler


class FakeWeatherCache:
    """Cache double recording force-refresh calls."""

    def __init__(self, failing_blocks: set[tuple[str, date]] | None = None) -> None:
        self.calls: list[tuple[str, date]] = []
        self.failing_blocks = failing_blocks or set()
        self.first_call_event = asyncio.Event()

    async def refresh_day(self, station_id: str, local_day: date) -> None:
        self.calls.append((station_id, local_day))
        self.first_call_event.set()
        if (station_id, local_day) in self.failing_blocks:
            raise AemetUnavailableError()


def _fixed_clock(moment: datetime):
    return lambda: moment


async def test_refresh_once_uses_lookback_days_ending_today_oldest_first() -> None:
    cache = FakeWeatherCache()
    scheduler = WeatherRefreshScheduler(
        cache,  # type: ignore[arg-type]
        station_ids=("89064", "89070"),
        lookback_days=3,
        refresh_hour_local=6,
        clock=_fixed_clock(datetime(2026, 7, 2, 10, 0, tzinfo=UTC)),
    )

    await scheduler.refresh_once()

    expected_days = [date(2026, 6, 30), date(2026, 7, 1), date(2026, 7, 2)]
    assert cache.calls == [
        ("89064", expected_days[0]),
        ("89064", expected_days[1]),
        ("89064", expected_days[2]),
        ("89070", expected_days[0]),
        ("89070", expected_days[1]),
        ("89070", expected_days[2]),
    ]


async def test_refresh_once_continues_after_single_block_failure() -> None:
    failing_day = date(2026, 7, 1)
    cache = FakeWeatherCache(failing_blocks={("89064", failing_day)})
    scheduler = WeatherRefreshScheduler(
        cache,  # type: ignore[arg-type]
        station_ids=("89064", "89070"),
        lookback_days=2,
        refresh_hour_local=6,
        clock=_fixed_clock(datetime(2026, 7, 2, 10, 0, tzinfo=UTC)),
    )

    await scheduler.refresh_once()

    assert len(cache.calls) == 4
    assert ("89070", date(2026, 7, 2)) in cache.calls


def test_next_run_at_same_day_and_next_day_in_madrid_time() -> None:
    cache = FakeWeatherCache()
    scheduler = WeatherRefreshScheduler(
        cache,  # type: ignore[arg-type]
        station_ids=("89064",),
        lookback_days=1,
        refresh_hour_local=6,
    )

    before_run = scheduler.next_run_at(parse_iso_datetime("2026-07-01T05:00:00"))
    after_run = scheduler.next_run_at(parse_iso_datetime("2026-07-01T07:00:00"))

    assert before_run.isoformat() == "2026-07-01T06:00:00+02:00"
    assert after_run.isoformat() == "2026-07-02T06:00:00+02:00"


def test_next_run_at_respects_winter_time_after_dst_change() -> None:
    cache = FakeWeatherCache()
    scheduler = WeatherRefreshScheduler(
        cache,  # type: ignore[arg-type]
        station_ids=("89064",),
        lookback_days=1,
        refresh_hour_local=6,
    )

    next_run = scheduler.next_run_at(parse_iso_datetime("2026-10-24T14:00:00"))

    assert next_run.isoformat() == "2026-10-25T06:00:00+01:00"


async def test_start_and_stop_run_initial_warmup_and_finish_cleanly() -> None:
    cache = FakeWeatherCache()
    scheduler = WeatherRefreshScheduler(
        cache,  # type: ignore[arg-type]
        station_ids=("89064",),
        lookback_days=1,
        refresh_hour_local=6,
        clock=_fixed_clock(datetime(2026, 7, 2, 10, 0, tzinfo=UTC)),
    )

    scheduler.start()
    await asyncio.wait_for(cache.first_call_event.wait(), timeout=1.0)
    await scheduler.stop()

    assert ("89064", date(2026, 7, 2)) in cache.calls


class FakeRefreshLock:
    """Refresh lock double returning a configured result/error."""

    def __init__(
        self,
        *,
        acquired: bool = True,
        acquire_error: Exception | None = None,
        release_error: Exception | None = None,
    ) -> None:
        self.acquired = acquired
        self.acquire_error = acquire_error
        self.release_error = release_error
        self.acquire_calls: list[tuple[str, str, int]] = []
        self.release_calls: list[tuple[str, str]] = []

    async def acquire(
        self, lock_name: str, owner_token: str, ttl_seconds: int
    ) -> bool:
        self.acquire_calls.append((lock_name, owner_token, ttl_seconds))
        if self.acquire_error is not None:
            raise self.acquire_error
        return self.acquired

    async def release(self, lock_name: str, owner_token: str) -> None:
        self.release_calls.append((lock_name, owner_token))
        if self.release_error is not None:
            raise self.release_error

    async def aclose(self) -> None:
        return None


async def test_refresh_once_acquires_and_releases_lock_around_cycle() -> None:
    cache = FakeWeatherCache()
    lock = FakeRefreshLock()
    scheduler = WeatherRefreshScheduler(
        cache,  # type: ignore[arg-type]
        station_ids=("89064",),
        lookback_days=1,
        refresh_hour_local=6,
        clock=_fixed_clock(datetime(2026, 7, 2, 10, 0, tzinfo=UTC)),
        refresh_lock=lock,
        lock_ttl_seconds=120,
    )

    await scheduler.refresh_once()

    assert len(cache.calls) == 1
    assert len(lock.acquire_calls) == 1
    lock_name, owner_token, ttl_seconds = lock.acquire_calls[0]
    assert lock_name == "weather-refresh"
    assert ttl_seconds == 120
    assert lock.release_calls == [("weather-refresh", owner_token)]


async def test_refresh_once_skips_when_another_worker_holds_lock() -> None:
    cache = FakeWeatherCache()
    lock = FakeRefreshLock(acquired=False)
    scheduler = WeatherRefreshScheduler(
        cache,  # type: ignore[arg-type]
        station_ids=("89064",),
        lookback_days=1,
        refresh_hour_local=6,
        refresh_lock=lock,
    )

    await scheduler.refresh_once()

    assert cache.calls == []
    assert lock.release_calls == []


async def test_refresh_once_skips_when_lock_backend_fails() -> None:
    cache = FakeWeatherCache()
    lock = FakeRefreshLock(acquire_error=DataStoreError())
    scheduler = WeatherRefreshScheduler(
        cache,  # type: ignore[arg-type]
        station_ids=("89064",),
        lookback_days=1,
        refresh_hour_local=6,
        refresh_lock=lock,
    )

    await scheduler.refresh_once()

    assert cache.calls == []


async def test_refresh_once_tolerates_release_failure_after_cycle() -> None:
    cache = FakeWeatherCache()
    lock = FakeRefreshLock(release_error=DataStoreError())
    scheduler = WeatherRefreshScheduler(
        cache,  # type: ignore[arg-type]
        station_ids=("89064",),
        lookback_days=1,
        refresh_hour_local=6,
        clock=_fixed_clock(datetime(2026, 7, 2, 10, 0, tzinfo=UTC)),
        refresh_lock=lock,
    )

    await scheduler.refresh_once()

    assert len(cache.calls) == 1


async def test_scheduled_refresh_skips_during_cooldown_after_manual_refresh() -> None:
    cache = FakeWeatherCache()
    clock_state = {"now": datetime(2026, 7, 2, 10, 0, tzinfo=UTC)}
    scheduler = WeatherRefreshScheduler(
        cache,  # type: ignore[arg-type]
        station_ids=("89064",),
        lookback_days=1,
        refresh_hour_local=6,
        clock=lambda: clock_state["now"],
        min_interval_seconds=3600,
    )

    manual_result = await scheduler.refresh_once()
    assert manual_result.status == RefreshCycleStatus.COMPLETED
    assert len(cache.calls) == 1

    clock_state["now"] += timedelta(minutes=2)
    scheduled_result = await scheduler.refresh_once(respect_cooldown=True)
    assert scheduled_result.status == RefreshCycleStatus.SKIPPED
    assert len(cache.calls) == 1

    clock_state["now"] += timedelta(hours=1)
    next_scheduled_result = await scheduler.refresh_once(respect_cooldown=True)
    assert next_scheduled_result.status == RefreshCycleStatus.COMPLETED
    assert len(cache.calls) == 2


async def test_manual_refresh_ignores_cooldown_and_runs_explicitly() -> None:
    cache = FakeWeatherCache()
    scheduler = WeatherRefreshScheduler(
        cache,  # type: ignore[arg-type]
        station_ids=("89064",),
        lookback_days=1,
        refresh_hour_local=6,
        clock=_fixed_clock(datetime(2026, 7, 2, 10, 0, tzinfo=UTC)),
        min_interval_seconds=3600,
    )

    await scheduler.refresh_once()
    await scheduler.refresh_once()

    assert len(cache.calls) == 2


async def test_failed_cycle_does_not_start_cooldown() -> None:
    failing_day = date(2026, 7, 2)
    cache = FakeWeatherCache(failing_blocks={("89064", failing_day)})
    scheduler = WeatherRefreshScheduler(
        cache,  # type: ignore[arg-type]
        station_ids=("89064",),
        lookback_days=1,
        refresh_hour_local=6,
        clock=_fixed_clock(datetime(2026, 7, 2, 10, 0, tzinfo=UTC)),
        min_interval_seconds=3600,
    )

    failed_result = await scheduler.refresh_once()
    assert failed_result.status == RefreshCycleStatus.COMPLETED
    assert failed_result.refreshed_blocks == 0
    assert failed_result.failed_blocks == 1

    scheduled_result = await scheduler.refresh_once(respect_cooldown=True)
    assert scheduled_result.status == RefreshCycleStatus.COMPLETED
    assert len(cache.calls) == 2


class FakeRefreshStateStore:
    """Shared state double used by two scheduler instances."""

    def __init__(self) -> None:
        self.state: dict[str, datetime] = {}

    async def get_last_successful_refresh(
        self, state_name: str
    ) -> datetime | None:
        return self.state.get(state_name)

    async def set_last_successful_refresh(
        self, state_name: str, moment: datetime
    ) -> None:
        self.state[state_name] = moment

    async def aclose(self) -> None:
        """No resources to close."""


async def test_shared_state_skips_scheduler_on_another_worker() -> None:
    shared_state = FakeRefreshStateStore()
    clock_state = {"now": datetime(2026, 7, 2, 10, 0, tzinfo=UTC)}
    cache_worker_a = FakeWeatherCache()
    cache_worker_b = FakeWeatherCache()
    scheduler_worker_a = WeatherRefreshScheduler(
        cache_worker_a,  # type: ignore[arg-type]
        station_ids=("89064",),
        lookback_days=1,
        refresh_hour_local=6,
        clock=lambda: clock_state["now"],
        min_interval_seconds=3600,
        state_store=shared_state,
    )
    scheduler_worker_b = WeatherRefreshScheduler(
        cache_worker_b,  # type: ignore[arg-type]
        station_ids=("89064",),
        lookback_days=1,
        refresh_hour_local=6,
        clock=lambda: clock_state["now"],
        min_interval_seconds=3600,
        state_store=shared_state,
    )

    await scheduler_worker_a.refresh_once()
    assert len(cache_worker_a.calls) == 1
    assert shared_state.state["weather-refresh"] == clock_state["now"]

    skipped_result = await scheduler_worker_b.refresh_once(respect_cooldown=True)
    assert skipped_result.status == RefreshCycleStatus.SKIPPED
    assert cache_worker_b.calls == []

    clock_state["now"] += timedelta(hours=1)
    completed_result = await scheduler_worker_b.refresh_once(
        respect_cooldown=True
    )
    assert completed_result.status == RefreshCycleStatus.COMPLETED
    assert len(cache_worker_b.calls) == 1
