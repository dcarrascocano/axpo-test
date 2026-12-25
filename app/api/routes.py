"""HTTP routes for the weather API."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from app.api.dependencies import (
    get_app_settings,
    get_refresh_scheduler,
    get_weather_service,
)
from app.api.security import (
    enforce_rate_limit,
    require_admin_api_key,
    require_api_key,
)
from app.config import Settings
from app.core.exceptions import (
    ErrorMessage,
    InvalidInputError,
    ServiceUnavailableError,
)
from app.domain.aggregation import Aggregation
from app.domain.timezones import UTC
from app.schemas.refresh import RefreshResponse
from app.schemas.weather import WeatherQuery, WeatherResponse
from app.services.refresh import RefreshCycleStatus, WeatherRefreshScheduler
from app.services.weather_service import WeatherService

router = APIRouter(prefix="/weather", tags=["weather"])


@router.get(
    "",
    response_model=WeatherResponse,
    response_model_exclude_unset=True,
    summary="Get aggregated AEMET Antarctic weather data",
)
async def get_weather(
    request: Request,
    start: Annotated[
        str,
        Query(
            description=(
                "Range start in ISO 8601 (YYYY-MM-DDTHH:MM:SS). "
                "Without offset it is interpreted as Europe/Madrid local time; "
                "with offset (e.g. +02:00 or Z) the instant is respected."
            ),
            examples=[
                "2026-10-25T01:00:00",
                "2026-10-25T01:00:00+02:00",
                "2026-10-25T01:00:00Z",
            ],
        ),
    ],
    end: Annotated[
        str,
        Query(
            description=(
                "Range end (exclusive) in ISO 8601 (YYYY-MM-DDTHH:MM:SS). "
                "Without offset it is interpreted as Europe/Madrid local time; "
                "with offset the instant is respected."
            ),
            examples=[
                "2026-10-25T04:00:00",
                "2026-10-25T04:00:00+01:00",
                "2026-10-25T03:00:00Z",
            ],
        ),
    ],
    station: Annotated[
        list[str],
        Query(
            min_length=1,
            description=(
                "One or more station IDs or aliases (repeat param or comma-separated). "
                "Examples: 89064, 89070, Juan Carlos I, Gabriel de Castilla."
            ),
            examples=["89064", "89070", "Juan Carlos I", "89064,89070"],
        ),
    ],
    weather_service: Annotated[WeatherService, Depends(get_weather_service)],
    active_settings: Annotated[Settings, Depends(get_app_settings)],
    _api_auth: Annotated[None, Depends(require_api_key)],
    _rate_limit: Annotated[None, Depends(enforce_rate_limit)],
    aggregation: Annotated[
        Aggregation,
        Query(
            description="none, hourly, daily or monthly",
            examples=["none", "hourly", "daily", "monthly"],
        ),
    ] = Aggregation.NONE,
    fields: Annotated[
        list[str] | None,
        Query(
            description=(
                "Fields to return: temperature, pressure, wind_speed (omit for all). "
                "Repeat param or comma-separated."
            ),
            examples=[
                "temperature",
                "pressure",
                "wind_speed",
                "temperature,pressure",
            ],
        ),
    ] = None,
) -> WeatherResponse:
    """Validate query parameters and return one result per requested station.

    ISO 8601 quick examples:
    - `2026-10-25T01:00:00` -> local Europe/Madrid (CEST, +02:00 on that date)
    - `2026-10-25T01:00:00+02:00` or `2026-10-24T23:00:00Z` -> same instant
    - Range is `[start, end)` and max `MAX_QUERY_RANGE_DAYS` (120 by default)
    """
    query = WeatherQuery.model_validate(
        {
            "start": start,
            "end": end,
            "stations": station,
            "aggregation": aggregation,
            "fields": fields,
        }
    )
    range_duration = query.end.astimezone(UTC) - query.start.astimezone(UTC)
    max_range = timedelta(days=active_settings.max_query_range_days)
    if range_duration > max_range:
        raise InvalidInputError(
            ErrorMessage.QUERY_RANGE_TOO_LARGE.format(
                max_days=active_settings.max_query_range_days
            )
        )
    return await weather_service.get_weather_data(query)


@router.post(
    "/refresh",
    response_model=RefreshResponse,
    summary="Trigger a manual AEMET refresh cycle",
)
async def trigger_manual_refresh(
    request: Request,
    refresh_scheduler: Annotated[
        WeatherRefreshScheduler,
        Depends(get_refresh_scheduler),
    ],
    _admin_auth: Annotated[None, Depends(require_admin_api_key)],
    _rate_limit: Annotated[None, Depends(enforce_rate_limit)],
) -> RefreshResponse:
    """Force refresh of configured recent stations/days from AEMET."""
    result = await refresh_scheduler.refresh_once()
    if result.status == RefreshCycleStatus.LOCK_ERROR:
        raise ServiceUnavailableError(ErrorMessage.REFRESH_LOCK_UNAVAILABLE)
    response_status: Literal["completed", "skipped"] = (
        "skipped" if result.status == RefreshCycleStatus.SKIPPED else "completed"
    )
    return RefreshResponse(
        status=response_status,
        refreshed_blocks=result.refreshed_blocks,
        failed_blocks=result.failed_blocks,
        lookback_days=result.lookback_days,
        stations=result.station_ids,
    )
