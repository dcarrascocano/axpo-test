"""Fixtures for end-to-end acceptance tests (only AEMET HTTP is mocked)."""

from __future__ import annotations

import asyncio
import itertools
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from urllib.parse import unquote

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings
from app.domain.timezones import MADRID
from app.main import create_app
from app.models.weather_block import Base

AEMET_BASE_URL = "https://opendata.aemet.es/opendata"
_ENVELOPE_URL_PATTERN = re.compile(
    r"https://opendata\.aemet\.es/opendata/api/antartida/datos/fechaini/.*"
)
_DATA_URL_PATTERN = re.compile(
    r"https://opendata\.aemet\.es/opendata/sh/acceptance/.*"
)
_ENVELOPE_PATH_PATTERN = re.compile(
    r"/api/antartida/datos/fechaini/([^/]+)/fechafin/([^/]+)/estacion/([^/]+)$"
)


@dataclass(frozen=True)
class MockedStationDay:
    """Captured respx routes for acceptance AEMET mocks."""

    envelope_route: respx.Route
    data_route: respx.Route | None = None


def _parse_aemet_utc(raw_value: str) -> datetime:
    """Parse an AEMET URL timestamp like 2025-01-15T00:00:00UTC."""
    cleaned_value = unquote(raw_value).removesuffix("UTC")
    return datetime.fromisoformat(cleaned_value).replace(tzinfo=UTC)


class AemetAcceptanceMock:
    """Dynamic AEMET fake supporting single-day and batched range requests."""

    def __init__(self, router: respx.MockRouter) -> None:
        self.router = router
        self._records_by_station_day: dict[
            tuple[str, date], list[dict[str, object]]
        ] = {}
        self._errors_by_station_day: dict[tuple[str, date], int] = {}
        self._data_payloads: dict[str, list[dict[str, object]]] = {}
        self._envelope_route = router.get(url__regex=_ENVELOPE_URL_PATTERN).mock(
            side_effect=self._handle_envelope
        )
        self._data_route = router.get(url__regex=_DATA_URL_PATTERN).mock(
            side_effect=self._handle_data
        )

    def mock_station_day(
        self,
        station_id: str,
        local_day: date,
        records: list[dict[str, object]],
    ) -> MockedStationDay:
        """Register fake records for one station/local-day block."""
        key = (station_id, local_day)
        self._errors_by_station_day.pop(key, None)
        self._records_by_station_day[key] = list(records)
        return MockedStationDay(
            envelope_route=self._envelope_route,
            data_route=self._data_route,
        )

    def mock_station_day_error(
        self,
        station_id: str,
        local_day: date,
        http_status: int,
    ) -> MockedStationDay:
        """Register an AEMET error status for one station/local-day block."""
        key = (station_id, local_day)
        self._records_by_station_day.pop(key, None)
        self._errors_by_station_day[key] = http_status
        return MockedStationDay(envelope_route=self._envelope_route)

    def _requested_local_days(
        self, start_text: str, end_text: str
    ) -> list[date]:
        request_start = _parse_aemet_utc(start_text)
        request_end = _parse_aemet_utc(end_text)
        first_day = request_start.astimezone(MADRID).date()
        last_day = request_end.astimezone(MADRID).date()
        return [
            first_day + timedelta(days=offset)
            for offset in range((last_day - first_day).days + 1)
        ]

    def _handle_envelope(self, request: httpx.Request) -> httpx.Response:
        requested_path = unquote(request.url.path)
        match = _ENVELOPE_PATH_PATTERN.search(requested_path)
        if match is None:
            return httpx.Response(500)
        start_text, end_text, station_id = match.groups()
        local_days = self._requested_local_days(start_text, end_text)

        combined_records: list[dict[str, object]] = []
        for local_day in local_days:
            key = (station_id, local_day)
            if key in self._errors_by_station_day:
                return httpx.Response(self._errors_by_station_day[key])
            if key not in self._records_by_station_day:
                return httpx.Response(404)
            combined_records.extend(self._records_by_station_day[key])

        token = len(self._data_payloads) + 1
        data_url = (
            f"https://opendata.aemet.es/opendata/sh/acceptance/{station_id}/{token}"
        )
        self._data_payloads[data_url] = combined_records
        return httpx.Response(
            200,
            json={"descripcion": "ok", "estado": 200, "datos": data_url},
        )

    def _handle_data(self, request: httpx.Request) -> httpx.Response:
        payload = self._data_payloads.get(str(request.url))
        if payload is None:
            return httpx.Response(404)
        return httpx.Response(200, json=payload)


@pytest.fixture
def aemet_mock() -> Iterator[AemetAcceptanceMock]:
    """Intercept AEMET HTTP calls during the whole acceptance test."""
    with respx.mock(assert_all_called=False) as router:
        yield AemetAcceptanceMock(router)


async def create_sql_schema(database_url: str) -> None:
    """Create ORM tables for a temporary SQLite acceptance database."""
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
    finally:
        await engine.dispose()


@pytest.fixture
def sql_schema_creator() -> Callable[[str], None]:
    """Return a sync helper to create ORM tables in a SQLite test database."""

    def create_schema(database_url: str) -> None:
        asyncio.run(create_sql_schema(database_url))

    return create_schema


@pytest.fixture
def acceptance_client_factory(
    settings_factory: Callable[..., Settings],
    tmp_path,
) -> Callable[..., TestClient]:
    """Build a TestClient with real app wiring but refresh/slow retries disabled."""
    database_counter = itertools.count(1)

    def build_client(**overrides: object) -> TestClient:
        base_overrides: dict[str, object] = {
            "refresh_enabled": False,
            "http_max_retries": 0,
            "log_level": "WARNING",
        }
        base_overrides.update(overrides)
        if "database_url" not in base_overrides:
            database_path = tmp_path / f"acceptance_{next(database_counter)}.db"
            database_url = f"sqlite+aiosqlite:///{database_path}"
            asyncio.run(create_sql_schema(database_url))
            base_overrides["database_url"] = database_url
        settings = settings_factory(**base_overrides)
        application = create_app(settings)
        return TestClient(application)

    return build_client


@pytest.fixture
def record_factory() -> Callable[..., dict[str, object]]:
    """Expose the raw AEMET record builder to acceptance tests."""
    return aemet_record


def aemet_record(
    station_name: str,
    timestamp_utc: datetime,
    *,
    temperature: float | str | None = None,
    pressure: float | str | None = None,
    wind_speed: float | str | None = None,
) -> dict[str, object]:
    """Build one raw AEMET-style record with UTC fhora."""
    record: dict[str, object] = {
        "nombre": station_name,
        "fhora": timestamp_utc.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if temperature is not None:
        record["temp"] = str(temperature)
    if pressure is not None:
        record["pres"] = str(pressure)
    if wind_speed is not None:
        record["vel"] = str(wind_speed)
    return record
