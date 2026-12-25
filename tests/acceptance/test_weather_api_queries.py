"""Acceptance tests for query combinations through the public HTTP API."""

from __future__ import annotations

from datetime import UTC, date, datetime


def test_multiple_stations_return_all_fields_by_default(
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
                temperature="1.0",
                pressure="1000.0",
                wind_speed="3.0",
            )
        ],
    )
    aemet_mock.mock_station_day(
        "89070",
        date(2026, 7, 1),
        [
            record_factory(
                "GABRIEL DE CASTILLA",
                datetime(2026, 7, 1, 10, 10, tzinfo=UTC),
                temperature="4.0",
                pressure="990.0",
                wind_speed="6.0",
            )
        ],
    )

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T12:00:00",
                "end": "2026-07-01T13:00:00",
                "station": ["89064", "89070"],
                "aggregation": "hourly",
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
                        "datetime": "2026-07-01T12:00:00+02:00",
                        "temperature": 1.0,
                        "pressure": 1000.0,
                        "wind_speed": 3.0,
                    }
                ],
            },
            {
                "station": "GABRIEL DE CASTILLA",
                "data": [
                    {
                        "datetime": "2026-07-01T12:00:00+02:00",
                        "temperature": 4.0,
                        "pressure": 990.0,
                        "wind_speed": 6.0,
                    }
                ],
            },
        ],
    }


def test_none_aggregation_returns_sorted_raw_samples_inside_range(
    acceptance_client_factory,
    aemet_mock,
    record_factory,
) -> None:
    records = [
        record_factory(
            "JUAN CARLOS I",
            datetime(2026, 7, 1, 10, 20, tzinfo=UTC),
            temperature="2.0",
        ),
        record_factory(
            "JUAN CARLOS I",
            datetime(2026, 7, 1, 10, 10, tzinfo=UTC),
            temperature="1.0",
        ),
        record_factory(
            "JUAN CARLOS I",
            datetime(2026, 7, 1, 10, 30, tzinfo=UTC),
            temperature="99.0",
        ),
        record_factory(
            "JUAN CARLOS I",
            datetime(2026, 7, 1, 9, 50, tzinfo=UTC),
            temperature="-99.0",
        ),
    ]
    aemet_mock.mock_station_day("89064", date(2026, 7, 1), records)

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T12:00:00",
                "end": "2026-07-01T12:30:00",
                "station": "89064",
                "aggregation": "none",
                "fields": "temperature",
            },
        )

    assert response.status_code == 200
    assert response.json() == {
        "aggregation": "none",
        "results": [
            {
                "station": "JUAN CARLOS I",
                "data": [
                    {
                        "datetime": "2026-07-01T12:10:00+02:00",
                        "temperature": 1.0,
                    },
                    {
                        "datetime": "2026-07-01T12:20:00+02:00",
                        "temperature": 2.0,
                    },
                ],
            }
        ],
    }


def test_daily_aggregation_combines_multiple_local_days(
    acceptance_client_factory,
    aemet_mock,
    record_factory,
) -> None:
    mocked_day_one = aemet_mock.mock_station_day(
        "89064",
        date(2026, 7, 1),
        [
            record_factory(
                "JUAN CARLOS I",
                datetime(2026, 7, 1, 10, 0, tzinfo=UTC),
                temperature="10.0",
                pressure="1000.0",
            )
        ],
    )
    mocked_day_two = aemet_mock.mock_station_day(
        "89064",
        date(2026, 7, 2),
        [
            record_factory(
                "JUAN CARLOS I",
                datetime(2026, 7, 2, 10, 0, tzinfo=UTC),
                temperature="20.0",
                pressure="1010.0",
            )
        ],
    )

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T00:00:00",
                "end": "2026-07-03T00:00:00",
                "station": "89064",
                "aggregation": "daily",
                "fields": ["temperature", "pressure"],
            },
        )

    assert response.status_code == 200
    assert response.json()["results"][0]["data"] == [
        {
            "datetime": "2026-07-01T00:00:00+02:00",
            "temperature": 10.0,
            "pressure": 1000.0,
        },
        {
            "datetime": "2026-07-02T00:00:00+02:00",
            "temperature": 20.0,
            "pressure": 1010.0,
        },
    ]
    assert mocked_day_one.envelope_route.call_count == 1
    assert mocked_day_one.data_route is not None
    assert mocked_day_one.data_route.call_count == 1
    assert mocked_day_two.envelope_route.call_count == 1


def test_monthly_aggregation_returns_calendar_month_label(
    acceptance_client_factory,
    aemet_mock,
    record_factory,
) -> None:
    aemet_mock.mock_station_day(
        "89070",
        date(2026, 7, 1),
        [
            record_factory(
                "GABRIEL DE CASTILLA",
                datetime(2026, 7, 1, 10, 0, tzinfo=UTC),
                temperature="10.0",
            )
        ],
    )
    aemet_mock.mock_station_day(
        "89070",
        date(2026, 7, 2),
        [
            record_factory(
                "GABRIEL DE CASTILLA",
                datetime(2026, 7, 2, 10, 0, tzinfo=UTC),
                temperature="20.0",
            )
        ],
    )

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T00:00:00",
                "end": "2026-07-03T00:00:00",
                "station": "89070",
                "aggregation": "monthly",
                "fields": "temperature",
            },
        )

    assert response.status_code == 200
    assert response.json()["results"][0]["data"] == [
        {
            "datetime": "2026-07-01T00:00:00+02:00",
            "temperature": 15.0,
        }
    ]


def test_friendly_station_name_alias_is_resolved(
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

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T12:00:00",
                "end": "2026-07-01T13:00:00",
                "station": "Juan Carlos I",
                "aggregation": "hourly",
                "fields": "temperature",
            },
        )

    assert response.status_code == 200
    assert response.json()["results"][0] == {
        "station": "JUAN CARLOS I",
        "data": [
            {
                "datetime": "2026-07-01T12:00:00+02:00",
                "temperature": 1.5,
            }
        ],
    }


def test_none_aggregation_includes_null_for_missing_requested_field(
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
                temperature="1.0",
            )
        ],
    )

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T12:00:00",
                "end": "2026-07-01T13:00:00",
                "station": "89064",
                "fields": ["temperature", "wind_speed"],
            },
        )

    assert response.status_code == 200
    assert response.json()["results"][0]["data"] == [
        {
            "datetime": "2026-07-01T12:10:00+02:00",
            "temperature": 1.0,
            "wind_speed": None,
        }
    ]
