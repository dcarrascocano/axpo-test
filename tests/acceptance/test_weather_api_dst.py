"""Acceptance tests for DST transitions through the public HTTP API."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from app.domain.timezones import parse_iso_datetime


def test_hourly_fall_back_returns_both_02_00_rows_with_offsets(
    acceptance_client_factory,
    aemet_mock,
    record_factory,
) -> None:
    records = [
        record_factory(
            "JUAN CARLOS I",
            datetime(2026, 10, 24, 23, 10, tzinfo=UTC),
            temperature="-1.0",
            pressure="987.0",
        ),
        record_factory(
            "JUAN CARLOS I",
            datetime(2026, 10, 25, 0, 10, tzinfo=UTC),
            temperature="-1.4",
            pressure="987.2",
        ),
        record_factory(
            "JUAN CARLOS I",
            datetime(2026, 10, 25, 1, 10, tzinfo=UTC),
            temperature="-1.6",
            pressure="987.0",
        ),
        record_factory(
            "JUAN CARLOS I",
            datetime(2026, 10, 25, 2, 10, tzinfo=UTC),
            temperature="-2.0",
        ),
    ]
    mocked_day = aemet_mock.mock_station_day(
        "89064", date(2026, 10, 25), records
    )

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-10-25T01:00:00",
                "end": "2026-10-25T04:00:00",
                "station": "89064",
                "aggregation": "hourly",
                "fields": ["temperature", "pressure"],
            },
        )

    assert response.status_code == 200
    assert response.json() == {
        "aggregation": "hourly",
        "results": [
            {
                "station": "JUAN CARLOS I",
                "data": [
                    {
                        "datetime": "2026-10-25T01:00:00+02:00",
                        "temperature": -1.0,
                        "pressure": 987.0,
                    },
                    {
                        "datetime": "2026-10-25T02:00:00+02:00",
                        "temperature": -1.4,
                        "pressure": 987.2,
                    },
                    {
                        "datetime": "2026-10-25T02:00:00+01:00",
                        "temperature": -1.6,
                        "pressure": 987.0,
                    },
                    {
                        "datetime": "2026-10-25T03:00:00+01:00",
                        "temperature": -2.0,
                        "pressure": None,
                    },
                ],
            }
        ],
    }
    assert mocked_day.envelope_route.call_count == 1
    assert mocked_day.data_route is not None
    assert mocked_day.data_route.call_count == 1


def test_daily_fall_back_row_spans_25_hours(
    acceptance_client_factory,
    aemet_mock,
    record_factory,
) -> None:
    start_utc = datetime(2026, 10, 24, 22, 0, tzinfo=UTC)
    records = [
        record_factory(
            "JUAN CARLOS I",
            start_utc + timedelta(hours=hour_offset),
            temperature=str(hour_offset),
        )
        for hour_offset in range(25)
    ]
    records.append(
        record_factory(
            "JUAN CARLOS I",
            datetime(2026, 10, 25, 23, 0, tzinfo=UTC),
            temperature="999",
        )
    )
    aemet_mock.mock_station_day("89064", date(2026, 10, 25), records)

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-10-25T00:00:00",
                "end": "2026-10-26T00:00:00",
                "station": "89064",
                "aggregation": "daily",
                "fields": "temperature",
            },
        )

    assert response.status_code == 200
    data = response.json()["results"][0]["data"]
    assert data == [
        {
            "datetime": "2026-10-25T00:00:00+02:00",
            "temperature": 12.0,
        }
    ]


def test_daily_spring_forward_row_spans_23_hours(
    acceptance_client_factory,
    aemet_mock,
    record_factory,
) -> None:
    start_utc = datetime(2026, 3, 28, 23, 0, tzinfo=UTC)
    records = [
        record_factory(
            "GABRIEL DE CASTILLA",
            start_utc + timedelta(hours=hour_offset),
            temperature=str(hour_offset),
        )
        for hour_offset in range(23)
    ]
    aemet_mock.mock_station_day("89070", date(2026, 3, 29), records)

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-03-29T00:00:00",
                "end": "2026-03-30T00:00:00",
                "station": "89070",
                "aggregation": "daily",
                "fields": "temperature",
            },
        )

    assert response.status_code == 200
    data = response.json()["results"][0]["data"]
    assert data == [
        {
            "datetime": "2026-03-29T00:00:00+01:00",
            "temperature": 11.0,
        }
    ]


def test_hourly_spring_forward_omits_non_existent_02_00_row(
    acceptance_client_factory,
    aemet_mock,
    record_factory,
) -> None:
    records = [
        record_factory(
            "JUAN CARLOS I",
            datetime(2026, 3, 29, 1, 10, tzinfo=UTC),
            temperature="4.0",
        )
    ]
    aemet_mock.mock_station_day("89064", date(2026, 3, 29), records)

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-03-29T00:00:00",
                "end": "2026-03-29T05:00:00",
                "station": "89064",
                "aggregation": "hourly",
                "fields": "temperature",
            },
        )

    assert response.status_code == 200
    data = response.json()["results"][0]["data"]
    assert [row["datetime"] for row in data] == [
        "2026-03-29T00:00:00+01:00",
        "2026-03-29T01:00:00+01:00",
        "2026-03-29T03:00:00+02:00",
        "2026-03-29T04:00:00+02:00",
    ]
    assert [row["temperature"] for row in data] == [None, None, 4.0, None]


def test_input_with_explicit_offset_is_converted_to_madrid_output(
    acceptance_client_factory,
    aemet_mock,
    record_factory,
) -> None:
    records = [
        record_factory(
            "JUAN CARLOS I",
            datetime(2026, 7, 1, 12, 10, tzinfo=UTC),
            temperature="10.0",
        )
    ]
    aemet_mock.mock_station_day("89064", date(2026, 7, 1), records)

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": parse_iso_datetime("2026-07-01T14:00:00+02:00").isoformat(),
                "end": "2026-07-01T15:00:00",
                "station": "89064",
                "aggregation": "hourly",
                "fields": "temperature",
            },
        )

    assert response.status_code == 200
    data = response.json()["results"][0]["data"]
    assert data == [
        {
            "datetime": "2026-07-01T14:00:00+02:00",
            "temperature": 10.0,
        }
    ]
