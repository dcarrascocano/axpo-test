"""Acceptance tests for the manual refresh endpoint."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.timezones import MADRID


def test_manual_refresh_endpoint_updates_recent_data(
    acceptance_client_factory,
    aemet_mock,
    record_factory,
) -> None:
    today = datetime.now(MADRID).date()
    noon_local = datetime(today.year, today.month, today.day, 12, tzinfo=MADRID)
    mocked_day = aemet_mock.mock_station_day(
        "89064",
        today,
        [
            record_factory(
                "JUAN CARLOS I",
                noon_local.astimezone(UTC),
                temperature="3.0",
            )
        ],
    )

    with acceptance_client_factory(
        refresh_stations="89064",
        refresh_lookback_days=1,
    ) as client:
        refresh_response = client.post("/weather/refresh")
        weather_response = client.get(
            "/weather",
            params={
                "start": noon_local.isoformat(),
                "end": (noon_local + timedelta(hours=1)).isoformat(),
                "station": "89064",
                "aggregation": "hourly",
                "fields": "temperature",
            },
        )

    assert refresh_response.status_code == 200
    assert refresh_response.json() == {
        "status": "completed",
        "refreshed_blocks": 1,
        "failed_blocks": 0,
        "lookback_days": 1,
        "stations": ["89064"],
    }
    assert weather_response.status_code == 200
    assert weather_response.json()["results"][0]["data"] == [
        {
            "datetime": noon_local.isoformat(),
            "temperature": 3.0,
        }
    ]
    assert mocked_day.envelope_route.call_count == 1
    assert mocked_day.data_route is not None
    assert mocked_day.data_route.call_count == 1


def test_manual_refresh_reports_failed_blocks_without_crashing(
    acceptance_client_factory,
    aemet_mock,
) -> None:
    today = datetime.now(MADRID).date()
    aemet_mock.mock_station_day_error("89064", today, 503)

    with acceptance_client_factory(
        refresh_stations="89064",
        refresh_lookback_days=1,
    ) as client:
        response = client.post("/weather/refresh")

    assert response.status_code == 200
    assert response.json() == {
        "status": "completed",
        "refreshed_blocks": 0,
        "failed_blocks": 1,
        "lookback_days": 1,
        "stations": ["89064"],
    }
