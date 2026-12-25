"""Tests for the async AEMET client (two-step fetch, retries and SSRF guard)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, datetime

import httpx
import pytest
import respx

from app.core.exceptions import (
    AemetAuthError,
    AemetRateLimitError,
    AemetResponseError,
    AemetTimeoutError,
    AemetUnavailableError,
    InvalidInputError,
    StationNotFoundError,
)
from app.services.aemet_client import AemetClient, format_aemet_datetime

_DATA_URL = "https://opendata.aemet.es/opendata/sh/test-data"
_ENVELOPE_PATTERN = re.compile(
    r"https://opendata\.aemet\.es/opendata/api/antartida/datos/fechaini/.*"
)


@pytest.fixture
def mocked_http() -> Iterator[respx.MockRouter]:
    """Intercept httpx requests and assert all mocked routes are called."""
    with respx.mock(assert_all_called=True) as router:
        yield router


def _envelope(datos_url: object = _DATA_URL, estado: int = 200) -> dict[str, object]:
    return {
        "descripcion": "ok",
        "estado": estado,
        "datos": datos_url,
        "metadatos": "https://opendata.aemet.es/metadata",
    }


def _mock_success_flow(
    router: respx.MockRouter,
    records: list[object],
) -> respx.Route:
    envelope_route = router.get(url__regex=_ENVELOPE_PATTERN).mock(
        return_value=httpx.Response(200, json=_envelope())
    )
    router.get(_DATA_URL).mock(
        return_value=httpx.Response(200, json=records)
    )
    return envelope_route


def test_format_aemet_datetime_converts_to_utc_and_rejects_naive() -> None:
    utc_time = datetime(2026, 7, 1, 14, 0, 0, tzinfo=UTC)
    plus_two_time = datetime.fromisoformat("2026-07-01T14:00:00+02:00")
    assert format_aemet_datetime(utc_time) == "2026-07-01T14:00:00UTC"
    assert format_aemet_datetime(plus_two_time) == "2026-07-01T12:00:00UTC"
    with pytest.raises(InvalidInputError):
        format_aemet_datetime(datetime(2026, 7, 1, 14, 0, 0))


async def test_fetch_station_data_performs_double_call_and_sends_api_key(
    settings_factory, mocked_http: respx.MockRouter
) -> None:
    settings = settings_factory()
    records = [{"nombre": "JUAN CARLOS I", "fhora": "2026-07-01T12:10:00Z", "temp": "1"}]
    envelope_route = _mock_success_flow(mocked_http, records)
    client = AemetClient(settings)

    result = await client.fetch_station_data(
        "89064",
        datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
        datetime(2026, 7, 1, 13, 0, tzinfo=UTC),
    )

    assert result == records
    request = envelope_route.calls[0].request
    assert request.headers["api_key"] == "test-api-key"
    assert "fechaini/2026-07-01T12:00:00UTC" in str(request.url)
    assert "fechafin/2026-07-01T12:59:59UTC" in str(request.url)
    assert "estacion/89064" in str(request.url)
    await client.aclose()


@pytest.mark.parametrize(
    ("http_status", "expected_error"),
    [
        (401, AemetAuthError),
        (403, AemetAuthError),
        (404, StationNotFoundError),
        (429, AemetRateLimitError),
        (500, AemetUnavailableError),
        (418, AemetResponseError),
    ],
)
async def test_fetch_station_data_translates_http_status_codes(
    settings_factory,
    mocked_http: respx.MockRouter,
    http_status: int,
    expected_error: type[Exception],
) -> None:
    settings = settings_factory(http_max_retries=0)
    mocked_http.get(url__regex=_ENVELOPE_PATTERN).mock(
        return_value=httpx.Response(http_status)
    )
    client = AemetClient(settings)

    with pytest.raises(expected_error):
        await client.fetch_station_data(
            "89064",
            datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
            datetime(2026, 7, 1, 13, 0, tzinfo=UTC),
        )
    await client.aclose()


async def test_fetch_station_data_translates_envelope_error_status(
    settings_factory, mocked_http: respx.MockRouter
) -> None:
    settings = settings_factory(http_max_retries=0)
    mocked_http.get(url__regex=_ENVELOPE_PATTERN).mock(
        return_value=httpx.Response(200, json=_envelope(estado=429))
    )
    client = AemetClient(settings)

    with pytest.raises(AemetRateLimitError):
        await client.fetch_station_data(
            "89064",
            datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
            datetime(2026, 7, 1, 13, 0, tzinfo=UTC),
        )
    await client.aclose()


async def test_fetch_station_data_retries_transient_server_error(
    settings_factory, mocked_http: respx.MockRouter
) -> None:
    settings = settings_factory(http_max_retries=1)
    records = [{"nombre": "BASE", "fhora": "2026-07-01T12:10:00Z", "temp": "1"}]
    envelope_route = mocked_http.get(url__regex=_ENVELOPE_PATTERN).mock(
        side_effect=[
            httpx.Response(503),
            httpx.Response(200, json=_envelope()),
        ]
    )
    mocked_http.get(_DATA_URL).mock(
        return_value=httpx.Response(200, json=records)
    )
    client = AemetClient(settings)

    result = await client.fetch_station_data(
        "89064",
        datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
        datetime(2026, 7, 1, 13, 0, tzinfo=UTC),
    )

    assert result == records
    assert envelope_route.call_count == 2
    await client.aclose()


async def test_fetch_station_data_maps_timeout_to_aemet_timeout_error(
    settings_factory, mocked_http: respx.MockRouter
) -> None:
    settings = settings_factory(http_max_retries=0)
    mocked_http.get(url__regex=_ENVELOPE_PATTERN).mock(
        side_effect=httpx.ReadTimeout("timed out")
    )
    client = AemetClient(settings)

    with pytest.raises(AemetTimeoutError):
        await client.fetch_station_data(
            "89064",
            datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
            datetime(2026, 7, 1, 13, 0, tzinfo=UTC),
        )
    await client.aclose()


async def test_fetch_station_data_maps_transport_error_to_unavailable(
    settings_factory, mocked_http: respx.MockRouter
) -> None:
    settings = settings_factory(http_max_retries=0)
    mocked_http.get(url__regex=_ENVELOPE_PATTERN).mock(
        side_effect=httpx.ConnectError("connection failed")
    )
    client = AemetClient(settings)

    with pytest.raises(AemetUnavailableError):
        await client.fetch_station_data(
            "89064",
            datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
            datetime(2026, 7, 1, 13, 0, tzinfo=UTC),
        )
    await client.aclose()


async def test_fetch_station_data_rejects_invalid_json(
    settings_factory, mocked_http: respx.MockRouter
) -> None:
    settings = settings_factory(http_max_retries=0)
    mocked_http.get(url__regex=_ENVELOPE_PATTERN).mock(
        return_value=httpx.Response(200, content=b"not-json")
    )
    client = AemetClient(settings)

    with pytest.raises(AemetResponseError):
        await client.fetch_station_data(
            "89064",
            datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
            datetime(2026, 7, 1, 13, 0, tzinfo=UTC),
        )
    await client.aclose()


@pytest.mark.parametrize(
    "unsafe_data_url",
    [
        "http://opendata.aemet.es/opendata/sh/test-data",
        "https://evil.example/opendata/sh/test-data",
        "https://user:pass@opendata.aemet.es/opendata/sh/test-data",
        "https://opendata.aemet.es:8443/opendata/sh/test-data",
        "https://opendata.aemet.es:notaport/opendata/sh/test-data",
        "",
        None,
    ],
)
async def test_fetch_station_data_rejects_unsafe_data_url(
    settings_factory,
    mocked_http: respx.MockRouter,
    unsafe_data_url: object,
) -> None:
    settings = settings_factory(http_max_retries=0)
    mocked_http.get(url__regex=_ENVELOPE_PATTERN).mock(
        return_value=httpx.Response(200, json=_envelope(datos_url=unsafe_data_url))
    )
    client = AemetClient(settings)

    with pytest.raises(AemetResponseError):
        await client.fetch_station_data(
            "89064",
            datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
            datetime(2026, 7, 1, 13, 0, tzinfo=UTC),
        )
    await client.aclose()


async def test_fetch_station_data_rejects_non_list_data_payload(
    settings_factory, mocked_http: respx.MockRouter
) -> None:
    settings = settings_factory(http_max_retries=0)
    mocked_http.get(url__regex=_ENVELOPE_PATTERN).mock(
        return_value=httpx.Response(200, json=_envelope())
    )
    mocked_http.get(_DATA_URL).mock(
        return_value=httpx.Response(200, json={"not": "a list"})
    )
    client = AemetClient(settings)

    with pytest.raises(AemetResponseError):
        await client.fetch_station_data(
            "89064",
            datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
            datetime(2026, 7, 1, 13, 0, tzinfo=UTC),
        )
    await client.aclose()


async def test_fetch_station_data_validates_inputs_before_network(
    settings_factory,
) -> None:
    settings = settings_factory(http_max_retries=0)
    client = AemetClient(settings)
    aware_start = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)

    with pytest.raises(InvalidInputError):
        await client.fetch_station_data(
            "89064/../bad",
            aware_start,
            datetime(2026, 7, 1, 13, 0, tzinfo=UTC),
        )
    with pytest.raises(InvalidInputError):
        await client.fetch_station_data(
            "89064",
            datetime(2026, 7, 1, 12, 0),
            datetime(2026, 7, 1, 13, 0, tzinfo=UTC),
        )
    assert (
        await client.fetch_station_data(
            "89064",
            aware_start,
            aware_start,
        )
        == []
    )
    await client.aclose()
