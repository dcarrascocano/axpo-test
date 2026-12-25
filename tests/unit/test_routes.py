"""Tests for HTTP routes, validation errors and error response format."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_rate_limiter
from app.api.routes import get_refresh_scheduler, get_weather_service
from app.core.exceptions import (
    AemetUnavailableError,
    ErrorCode,
    ErrorMessage,
    StationNotFoundError,
)
from app.domain.aggregation import Aggregation, WeatherField
from app.domain.timezones import parse_iso_datetime
from app.main import create_app
from app.schemas.weather import (
    StationData,
    WeatherRecord,
    WeatherResponse,
)
from app.services.refresh import RefreshCycleResult, RefreshCycleStatus


class StubWeatherService:
    """Weather service double returning a fixed response or raising an error."""

    def __init__(
        self,
        response: WeatherResponse | None = None,
        error: Exception | None = None,
    ) -> None:
        self.response = response
        self.error = error
        self.queries = []

    async def get_weather_data(self, query):
        self.queries.append(query)
        if self.error is not None:
            raise self.error
        assert self.response is not None
        return self.response


class StubRefreshScheduler:
    """Refresh scheduler double returning a predefined cycle result."""

    def __init__(self, result: RefreshCycleResult) -> None:
        self.result = result
        self.calls = 0

    async def refresh_once(self) -> RefreshCycleResult:
        self.calls += 1
        return self.result


class FakeRateLimiter:
    """In-memory fixed-limit rate limiter double for route tests."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.counts: dict[str, int] = {}
        self.calls: list[tuple[str, int]] = []

    async def allow(self, bucket_key: str, limit: int) -> bool:
        self.calls.append((bucket_key, limit))
        self.counts[bucket_key] = self.counts.get(bucket_key, 0) + 1
        return self.counts[bucket_key] <= self.limit


def _build_client(
    settings,
    stub_service: StubWeatherService,
    *,
    refresh_scheduler: StubRefreshScheduler | None = None,
    rate_limiter: FakeRateLimiter | None = None,
    raise_server_exceptions: bool = True,
) -> TestClient:
    application = create_app(settings)
    application.dependency_overrides[get_weather_service] = lambda: stub_service
    if refresh_scheduler is not None:
        application.dependency_overrides[get_refresh_scheduler] = (
            lambda: refresh_scheduler
        )
    if rate_limiter is not None:
        application.dependency_overrides[get_rate_limiter] = lambda: rate_limiter
    return TestClient(application, raise_server_exceptions=raise_server_exceptions)


def _default_response() -> WeatherResponse:
    return WeatherResponse(
        aggregation=Aggregation.HOURLY,
        results=[
            StationData(
                station="JUAN CARLOS I",
                data=[
                    WeatherRecord(
                        datetime=parse_iso_datetime("2026-10-25T02:00:00+02:00"),
                        temperature=-1.4,
                    )
                ],
            )
        ],
    )


def test_health_endpoint_and_security_header(test_settings) -> None:
    stub_service = StubWeatherService(response=_default_response())
    with _build_client(test_settings, stub_service) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_openapi_schema_exposes_iso_and_station_examples(test_settings) -> None:
    stub_service = StubWeatherService(response=_default_response())
    with _build_client(test_settings, stub_service) as client:
        response = client.get("/openapi.json")

    assert response.status_code == 200
    parameters = {
        parameter["name"]: parameter
        for parameter in response.json()["paths"]["/weather"]["get"]["parameters"]
    }
    start_examples = parameters["start"]["schema"]["examples"]
    station_examples = parameters["station"]["schema"]["examples"]
    aggregation_examples = parameters["aggregation"]["schema"]["examples"]
    fields_examples = parameters["fields"]["schema"]["examples"]
    assert "2026-10-25T01:00:00" in start_examples
    assert "2026-10-25T01:00:00+02:00" in start_examples
    assert "Juan Carlos I" in station_examples
    assert "hourly" in aggregation_examples
    assert "temperature" in fields_examples


def test_weather_endpoint_returns_only_explicit_fields(test_settings) -> None:
    stub_service = StubWeatherService(response=_default_response())
    with _build_client(test_settings, stub_service) as client:
        response = client.get(
            "/weather",
            params=[
                ("start", "2026-10-25T01:00:00"),
                ("end", "2026-10-25T04:00:00"),
                ("station", "89064"),
                ("aggregation", "hourly"),
                ("fields", "temperature"),
            ],
        )

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "aggregation": "hourly",
        "results": [
            {
                "station": "JUAN CARLOS I",
                "data": [
                    {
                        "datetime": "2026-10-25T02:00:00+02:00",
                        "temperature": -1.4,
                    }
                ],
            }
        ],
    }
    query = stub_service.queries[0]
    assert query.stations == ("89064",)
    assert query.aggregation == Aggregation.HOURLY
    assert query.fields == (WeatherField.TEMPERATURE,)


def test_weather_endpoint_accepts_comma_separated_stations_and_fields(
    test_settings,
) -> None:
    stub_service = StubWeatherService(response=_default_response())
    with _build_client(test_settings, stub_service) as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T12:00:00",
                "end": "2026-07-01T13:00:00",
                "station": "89064,89070",
                "fields": "temperature,pressure",
            },
        )

    assert response.status_code == 200
    query = stub_service.queries[0]
    assert query.stations == ("89064", "89070")
    assert query.fields == (WeatherField.TEMPERATURE, WeatherField.PRESSURE)


def test_weather_endpoint_resolves_station_aliases_and_deduplicates(
    test_settings,
) -> None:
    stub_service = StubWeatherService(response=_default_response())
    with _build_client(test_settings, stub_service) as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T12:00:00",
                "end": "2026-07-01T13:00:00",
                "station": "Juan Carlos I, 89064, Gabriel de Castilla",
            },
        )

    assert response.status_code == 200
    assert stub_service.queries[0].stations == ("89064", "89070")


def test_weather_endpoint_keeps_requested_null_fields(test_settings) -> None:
    stub_response = WeatherResponse(
        aggregation=Aggregation.HOURLY,
        results=[
            StationData(
                station="JUAN CARLOS I",
                data=[
                    WeatherRecord(
                        datetime=parse_iso_datetime("2026-07-01T12:00:00"),
                        temperature=None,
                    )
                ],
            )
        ],
    )
    stub_service = StubWeatherService(response=stub_response)
    with _build_client(test_settings, stub_service) as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T12:00:00",
                "end": "2026-07-01T13:00:00",
                "station": "89064",
                "fields": "temperature",
            },
        )

    assert response.status_code == 200
    record = response.json()["results"][0]["data"][0]
    assert record == {
        "datetime": "2026-07-01T12:00:00+02:00",
        "temperature": None,
    }


@pytest.mark.parametrize(
    "params",
    [
        {
            "start": "not-a-date",
            "end": "2026-07-01T13:00:00",
            "station": "89064",
        },
        {
            "start": "2026-07-01T14:00:00",
            "end": "2026-07-01T13:00:00",
            "station": "89064",
        },
        {
            "start": "2026-07-01T12:00:00",
            "end": "2026-07-01T13:00:00",
            "station": "89064",
            "fields": "unknown_field",
        },
        {
            "start": "2026-07-01T12:00:00",
            "end": "2026-07-01T13:00:00",
            "station": "89064",
            "aggregation": "weekly",
        },
        {
            "start": "2026-07-01T12:00:00",
            "end": "2026-07-01T13:00:00",
        },
        {
            "start": "2026-07-01T12:00:00",
            "end": "2026-07-01T13:00:00",
            "station": "bad-station!",
        },
        {
            "start": "2026-03-29T02:30:00",
            "end": "2026-03-29T04:00:00",
            "station": "89064",
        },
    ],
)
def test_weather_endpoint_validation_errors_return_422(
    test_settings, params: dict[str, str]
) -> None:
    stub_service = StubWeatherService(response=_default_response())
    with _build_client(test_settings, stub_service) as client:
        response = client.get("/weather", params=params)

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == ErrorCode.INVALID_INPUT.value
    assert body["error"]["message"] == ErrorMessage.INVALID_INPUT.value
    assert body["error"]["details"]
    assert stub_service.queries == []


@pytest.mark.parametrize(
    ("error", "expected_status", "expected_code"),
    [
        (
            AemetUnavailableError(),
            503,
            ErrorCode.AEMET_UNAVAILABLE.value,
        ),
        (
            StationNotFoundError(),
            404,
            ErrorCode.STATION_NOT_FOUND.value,
        ),
    ],
)
def test_weather_endpoint_maps_app_errors_to_json(
    test_settings,
    error: Exception,
    expected_status: int,
    expected_code: str,
) -> None:
    stub_service = StubWeatherService(error=error)
    with _build_client(test_settings, stub_service) as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T12:00:00",
                "end": "2026-07-01T13:00:00",
                "station": "89064",
            },
        )

    assert response.status_code == expected_status
    assert response.json()["error"]["code"] == expected_code


def test_range_larger_than_configured_maximum_returns_422(
    test_settings,
) -> None:
    stub_service = StubWeatherService(response=_default_response())
    with _build_client(test_settings, stub_service) as client:
        response = client.get(
            "/weather",
            params={
                "start": "2025-01-01T00:00:00",
                "end": "2025-06-01T00:00:00",
                "station": "89064",
            },
        )

    assert response.status_code == 422
    assert response.json()["error"] == {
        "code": "invalid_input",
        "message": "Date range exceeds the maximum allowed of 120 days",
    }
    assert stub_service.queries == []


def test_manual_refresh_endpoint_returns_cycle_summary(test_settings) -> None:
    result = RefreshCycleResult(
        status=RefreshCycleStatus.COMPLETED,
        refreshed_blocks=3,
        failed_blocks=1,
        lookback_days=3,
        station_ids=("89064", "89070"),
    )
    stub_scheduler = StubRefreshScheduler(result)
    stub_service = StubWeatherService(response=_default_response())
    with _build_client(
        test_settings,
        stub_service,
        refresh_scheduler=stub_scheduler,
    ) as client:
        response = client.post("/weather/refresh")

    assert response.status_code == 200
    assert response.json() == {
        "status": "completed",
        "refreshed_blocks": 3,
        "failed_blocks": 1,
        "lookback_days": 3,
        "stations": ["89064", "89070"],
    }
    assert stub_scheduler.calls == 1


def test_manual_refresh_endpoint_reports_skipped_lock(test_settings) -> None:
    result = RefreshCycleResult(
        status=RefreshCycleStatus.SKIPPED,
        refreshed_blocks=0,
        failed_blocks=0,
        lookback_days=3,
        station_ids=("89064",),
    )
    stub_scheduler = StubRefreshScheduler(result)
    stub_service = StubWeatherService(response=_default_response())
    with _build_client(
        test_settings,
        stub_service,
        refresh_scheduler=stub_scheduler,
    ) as client:
        response = client.post("/weather/refresh")

    assert response.status_code == 200
    assert response.json()["status"] == "skipped"
    assert response.json()["refreshed_blocks"] == 0


def test_manual_refresh_endpoint_maps_lock_backend_error_to_503(
    test_settings,
) -> None:
    result = RefreshCycleResult(
        status=RefreshCycleStatus.LOCK_ERROR,
        refreshed_blocks=0,
        failed_blocks=0,
        lookback_days=3,
        station_ids=("89064",),
    )
    stub_scheduler = StubRefreshScheduler(result)
    stub_service = StubWeatherService(response=_default_response())
    with _build_client(
        test_settings,
        stub_service,
        refresh_scheduler=stub_scheduler,
    ) as client:
        response = client.post("/weather/refresh")

    assert response.status_code == 503
    assert response.json()["error"] == {
        "code": "service_unavailable",
        "message": "Refresh lock backend unavailable",
    }


def test_weather_endpoint_requires_api_key_when_auth_enabled(
    settings_factory,
) -> None:
    settings = settings_factory(
        api_auth_enabled=True,
        api_key="public-key",
        admin_api_key="admin-key",
    )
    stub_service = StubWeatherService(response=_default_response())
    params = {
        "start": "2026-07-01T12:00:00",
        "end": "2026-07-01T13:00:00",
        "station": "89064",
    }
    with _build_client(settings, stub_service) as client:
        missing_key_response = client.get("/weather", params=params)
        wrong_key_response = client.get(
            "/weather",
            params=params,
            headers={"X-API-Key": "wrong-key"},
        )
        valid_key_response = client.get(
            "/weather",
            params=params,
            headers={"X-API-Key": "public-key"},
        )

    assert missing_key_response.status_code == 401
    assert missing_key_response.json()["error"] == {
        "code": "unauthorized",
        "message": "Invalid or missing API key",
    }
    assert wrong_key_response.status_code == 401
    assert valid_key_response.status_code == 200
    assert len(stub_service.queries) == 1


def test_manual_refresh_requires_admin_key_when_auth_enabled(
    settings_factory,
) -> None:
    settings = settings_factory(
        api_auth_enabled=True,
        api_key="public-key",
        admin_api_key="admin-key",
    )
    result = RefreshCycleResult(
        status=RefreshCycleStatus.COMPLETED,
        refreshed_blocks=1,
        failed_blocks=0,
        lookback_days=1,
        station_ids=("89064",),
    )
    stub_scheduler = StubRefreshScheduler(result)
    stub_service = StubWeatherService(response=_default_response())
    with _build_client(
        settings,
        stub_service,
        refresh_scheduler=stub_scheduler,
    ) as client:
        missing_response = client.post("/weather/refresh")
        public_key_response = client.post(
            "/weather/refresh",
            headers={"X-API-Key": "public-key"},
        )
        admin_response = client.post(
            "/weather/refresh",
            headers={"X-API-Key": "admin-key"},
        )

    assert missing_response.status_code == 401
    assert missing_response.json()["error"]["message"] == (
        "Invalid or missing admin API key"
    )
    assert public_key_response.status_code == 401
    assert admin_response.status_code == 200
    assert stub_scheduler.calls == 1


def test_rate_limit_exceeded_returns_429(settings_factory) -> None:
    settings = settings_factory(rate_limit_requests_per_minute=2)
    stub_service = StubWeatherService(response=_default_response())
    rate_limiter = FakeRateLimiter(limit=2)
    params = {
        "start": "2026-07-01T12:00:00",
        "end": "2026-07-01T13:00:00",
        "station": "89064",
    }
    with _build_client(
        settings,
        stub_service,
        rate_limiter=rate_limiter,
    ) as client:
        first_response = client.get("/weather", params=params)
        second_response = client.get("/weather", params=params)
        third_response = client.get("/weather", params=params)

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert third_response.status_code == 429
    assert third_response.json()["error"] == {
        "code": "rate_limited",
        "message": "Rate limit exceeded; retry later",
    }
    assert len(stub_service.queries) == 2
    assert len(rate_limiter.calls) == 3


def test_rate_limit_cannot_be_bypassed_with_spoofed_api_key_when_auth_disabled(
    settings_factory,
) -> None:
    settings = settings_factory(rate_limit_requests_per_minute=2)
    stub_service = StubWeatherService(response=_default_response())
    rate_limiter = FakeRateLimiter(limit=2)
    params = {
        "start": "2026-07-01T12:00:00",
        "end": "2026-07-01T13:00:00",
        "station": "89064",
    }
    with _build_client(
        settings,
        stub_service,
        rate_limiter=rate_limiter,
    ) as client:
        statuses = [
            client.get(
                "/weather",
                params=params,
                headers={"X-API-Key": f"invented-key-{index}"},
            ).status_code
            for index in range(3)
        ]

    assert statuses == [200, 200, 429]
    bucket_keys = {bucket_key for bucket_key, _ in rate_limiter.calls}
    assert len(bucket_keys) == 1
    assert len(stub_service.queries) == 2


def test_unexpected_errors_return_safe_500_without_internal_details(
    test_settings,
) -> None:
    stub_service = StubWeatherService(error=RuntimeError("secret internal details"))
    with _build_client(
        test_settings,
        stub_service,
        raise_server_exceptions=False,
    ) as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T12:00:00",
                "end": "2026-07-01T13:00:00",
                "station": "89064",
            },
        )

    assert response.status_code == 500
    body = response.json()
    assert body == {
        "error": {
            "code": ErrorCode.APP.value,
            "message": ErrorMessage.APP.value,
        }
    }
    assert "secret internal details" not in response.text
