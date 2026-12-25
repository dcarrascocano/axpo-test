"""Acceptance test for the optional SQL cache backend persistence."""

from __future__ import annotations

from datetime import UTC, date, datetime


def test_sql_backup_persists_blocks_across_app_restarts(
    acceptance_client_factory,
    aemet_mock,
    record_factory,
    tmp_path,
    sql_schema_creator,
) -> None:
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'weather.db'}"
    sql_schema_creator(database_url)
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
        database_url=database_url,
    ) as first_client:
        first_response = first_client.get("/weather", params=params)

    assert first_response.status_code == 200
    assert mocked_day.envelope_route.call_count == 1

    with acceptance_client_factory(
        database_url=database_url,
    ) as second_client:
        second_response = second_client.get("/weather", params=params)

    assert second_response.status_code == 200
    assert second_response.json() == first_response.json()
    assert mocked_day.envelope_route.call_count == 1
    assert mocked_day.data_route is not None
    assert mocked_day.data_route.call_count == 1
