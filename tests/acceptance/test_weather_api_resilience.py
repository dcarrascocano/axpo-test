"""Acceptance tests for caching, upstream failures and validation errors."""

from __future__ import annotations

from datetime import UTC, date, datetime


def test_repeated_identical_queries_hit_aemet_only_once(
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

    with acceptance_client_factory() as client:
        first_response = client.get("/weather", params=params)
        second_response = client.get("/weather", params=params)

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert first_response.json() == second_response.json()
    assert mocked_day.envelope_route.call_count == 1
    assert mocked_day.data_route is not None
    assert mocked_day.data_route.call_count == 1


def test_aemet_unavailable_returns_controlled_503_error(
    acceptance_client_factory,
    aemet_mock,
) -> None:
    aemet_mock.mock_station_day_error("89064", date(2026, 7, 1), 503)

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T12:00:00",
                "end": "2026-07-01T13:00:00",
                "station": "89064",
            },
        )

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "aemet_unavailable",
            "message": "AEMET service unavailable",
        }
    }


def test_aemet_auth_error_returns_controlled_502_error(
    acceptance_client_factory,
    aemet_mock,
) -> None:
    aemet_mock.mock_station_day_error("89064", date(2026, 7, 1), 401)

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T12:00:00",
                "end": "2026-07-01T13:00:00",
                "station": "89064",
            },
        )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "aemet_auth_error"


def test_missing_aemet_station_day_is_served_as_null_metrics(
    acceptance_client_factory,
    aemet_mock,
) -> None:
    mocked_day = aemet_mock.mock_station_day_error(
        "89064", date(2026, 7, 1), 404
    )
    params = {
        "start": "2026-07-01T12:00:00",
        "end": "2026-07-01T13:00:00",
        "station": "89064",
        "aggregation": "hourly",
        "fields": "temperature",
    }

    with acceptance_client_factory() as client:
        first_response = client.get("/weather", params=params)
        second_response = client.get("/weather", params=params)

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    expected_data = [
        {
            "datetime": "2026-07-01T12:00:00+02:00",
            "temperature": None,
        }
    ]
    assert first_response.json()["results"][0]["data"] == expected_data
    assert second_response.json()["results"][0]["data"] == expected_data
    assert mocked_day.envelope_route.call_count == 1


def test_invalid_query_returns_422_without_contacting_aemet(
    acceptance_client_factory,
    aemet_mock,
) -> None:
    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-03-29T02:30:00",
                "end": "2026-03-29T04:00:00",
                "station": "89064",
                "fields": "not_a_field",
            },
        )

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "invalid_input"
    assert body["error"]["details"]
    assert aemet_mock.router.calls.call_count == 0


def test_unknown_station_returns_404_without_calling_aemet(
    acceptance_client_factory,
    aemet_mock,
) -> None:
    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T12:00:00",
                "end": "2026-07-01T13:00:00",
                "station": "999999",
            },
        )

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "station_not_found",
            "message": "Unknown station: 999999",
        }
    }
    assert aemet_mock.router.calls.call_count == 0


def test_partial_response_when_one_station_fails(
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
    aemet_mock.mock_station_day_error("89070", date(2026, 7, 1), 503)

    with acceptance_client_factory() as client:
        response = client.get(
            "/weather",
            params={
                "start": "2026-07-01T12:00:00",
                "end": "2026-07-01T13:00:00",
                "station": ["89064", "89070"],
                "aggregation": "hourly",
                "fields": "temperature",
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
                        "temperature": 1.5,
                    }
                ],
            },
            {
                "station": "89070",
                "data": [],
                "error": {
                    "code": "aemet_unavailable",
                    "message": "AEMET service unavailable",
                },
            },
        ],
    }
