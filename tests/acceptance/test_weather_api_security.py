"""Acceptance tests for optional API authentication and rate limiting."""

from __future__ import annotations

from datetime import UTC, date, datetime


def test_api_key_protects_weather_endpoint(
    acceptance_client_factory,
    aemet_mock,
    record_factory,
) -> None:
    aemet_mock.mock_station_day(
        "89064",
        date(2026, 7, 1),
        [
            record_factory(
                "JUAN CARLOS I",
                datetime(2026, 7, 1, 10, 10, tzinfo=UTC),
                temperature="1.5",
            )
        ],
    )
    params = {
        "start": "2026-07-01T12:00:00",
        "end": "2026-07-01T13:00:00",
        "station": "89064",
        "aggregation": "hourly",
        "fields": "temperature",
    }
    with acceptance_client_factory(
        api_auth_enabled=True,
        api_key="public-key",
        admin_api_key="admin-key",
    ) as client:
        missing_key_response = client.get("/weather", params=params)
        valid_key_response = client.get(
            "/weather",
            params=params,
            headers={"X-API-Key": "public-key"},
        )

    assert missing_key_response.status_code == 401
    assert missing_key_response.json()["error"]["code"] == "unauthorized"
    assert valid_key_response.status_code == 200
    assert valid_key_response.json()["results"][0]["data"][0]["temperature"] == 1.5


def test_rate_limit_blocks_second_request_in_same_window(
    acceptance_client_factory,
    aemet_mock,
    record_factory,
) -> None:
    mocked_day = aemet_mock.mock_station_day(
        "89064",
        date(2026, 7, 1),
        [
            record_factory(
                "JUAN CARLOS I",
                datetime(2026, 7, 1, 10, 10, tzinfo=UTC),
                temperature="1.5",
            )
        ],
    )
    params = {
        "start": "2026-07-01T12:00:00",
        "end": "2026-07-01T13:00:00",
        "station": "89064",
        "aggregation": "hourly",
        "fields": "temperature",
    }
    with acceptance_client_factory(
        rate_limit_requests_per_minute=1,
    ) as client:
        first_response = client.get("/weather", params=params)
        second_response = client.get("/weather", params=params)

    assert first_response.status_code == 200
    assert second_response.status_code == 429
    assert second_response.json()["error"]["code"] == "rate_limited"
    assert mocked_day.envelope_route.call_count == 1
