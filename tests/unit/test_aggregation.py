"""Tests for local-time aggregation and DST boundary handling."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.aggregation import (
    ALL_FIELDS,
    Aggregation,
    WeatherField,
    WeatherSample,
    aggregate_samples,
)
from app.domain.timezones import parse_iso_datetime


def _sample_temperatures(samples: list[WeatherSample]) -> list[float | None]:
    return [sample.temperature for sample in samples]


def test_none_aggregation_filters_range_sorts_and_selects_fields() -> None:
    start = parse_iso_datetime("2026-07-01T12:00:00")
    end = parse_iso_datetime("2026-07-01T13:00:00")
    samples = [
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T12:30:00"),
            temperature=20.0,
            pressure=1000.0,
            wind_speed=3.0,
        ),
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T12:10:00"),
            temperature=10.0,
            pressure=990.0,
            wind_speed=1.0,
        ),
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T13:00:00"),
            temperature=99.0,
        ),
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T11:50:00"),
            temperature=-99.0,
        ),
    ]

    result = aggregate_samples(
        samples,
        start,
        end,
        Aggregation.NONE,
        (WeatherField.TEMPERATURE,),
    )

    assert _sample_temperatures(result) == [10.0, 20.0]
    assert all(sample.pressure is None and sample.wind_speed is None for sample in result)


def test_hourly_fall_back_emits_both_02_00_hours_with_distinct_offsets() -> None:
    start = parse_iso_datetime("2026-10-25T01:00:00")
    end = parse_iso_datetime("2026-10-25T04:00:00")
    first_two = WeatherSample(
        datetime=datetime(2026, 10, 25, 0, 30, tzinfo=UTC),
        temperature=1.0,
    )
    second_two = WeatherSample(
        datetime=datetime(2026, 10, 25, 1, 30, tzinfo=UTC),
        temperature=2.0,
    )

    result = aggregate_samples(
        [first_two, second_two],
        start,
        end,
        Aggregation.HOURLY,
        ALL_FIELDS,
    )

    assert [sample.datetime.isoformat() for sample in result] == [
        "2026-10-25T01:00:00+02:00",
        "2026-10-25T02:00:00+02:00",
        "2026-10-25T02:00:00+01:00",
        "2026-10-25T03:00:00+01:00",
    ]
    assert _sample_temperatures(result) == [None, 1.0, 2.0, None]


def test_hourly_spring_forward_skips_non_existent_02_00_hour() -> None:
    start = parse_iso_datetime("2026-03-29T00:00:00")
    end = parse_iso_datetime("2026-03-29T05:00:00")

    result = aggregate_samples(
        [],
        start,
        end,
        Aggregation.HOURLY,
        ALL_FIELDS,
    )

    assert [sample.datetime.isoformat() for sample in result] == [
        "2026-03-29T00:00:00+01:00",
        "2026-03-29T01:00:00+01:00",
        "2026-03-29T03:00:00+02:00",
        "2026-03-29T04:00:00+02:00",
    ]


def test_daily_fall_back_bucket_contains_25_hours() -> None:
    start_utc = datetime(2026, 10, 24, 22, 0, tzinfo=UTC)
    samples = [
        WeatherSample(datetime=start_utc + timedelta(hours=index), temperature=float(index))
        for index in range(25)
    ]
    samples.append(
        WeatherSample(
            datetime=datetime(2026, 10, 25, 23, 0, tzinfo=UTC),
            temperature=999.0,
        )
    )

    result = aggregate_samples(
        samples,
        parse_iso_datetime("2026-10-25T00:00:00"),
        parse_iso_datetime("2026-10-26T00:00:00"),
        Aggregation.DAILY,
        ALL_FIELDS,
    )

    assert len(result) == 1
    assert result[0].datetime.isoformat() == "2026-10-25T00:00:00+02:00"
    assert result[0].temperature == 12.0
    assert result[0].pressure is None


def test_daily_spring_forward_bucket_contains_23_hours() -> None:
    start_utc = datetime(2026, 3, 28, 23, 0, tzinfo=UTC)
    samples = [
        WeatherSample(datetime=start_utc + timedelta(hours=index), temperature=float(index))
        for index in range(23)
    ]

    result = aggregate_samples(
        samples,
        parse_iso_datetime("2026-03-29T00:00:00"),
        parse_iso_datetime("2026-03-30T00:00:00"),
        Aggregation.DAILY,
        ALL_FIELDS,
    )

    assert len(result) == 1
    assert result[0].datetime.isoformat() == "2026-03-29T00:00:00+01:00"
    assert result[0].temperature == 11.0


def test_monthly_aggregation_emits_empty_months_as_none() -> None:
    samples = [
        WeatherSample(
            datetime=parse_iso_datetime("2026-01-10T10:00:00"),
            temperature=10.0,
        ),
        WeatherSample(
            datetime=parse_iso_datetime("2026-01-20T10:00:00"),
            temperature=20.0,
        ),
        WeatherSample(
            datetime=parse_iso_datetime("2026-03-01T00:00:00"),
            temperature=500.0,
        ),
    ]

    result = aggregate_samples(
        samples,
        parse_iso_datetime("2026-01-01T00:00:00"),
        parse_iso_datetime("2026-03-01T00:00:00"),
        Aggregation.MONTHLY,
        (WeatherField.TEMPERATURE,),
    )

    assert [sample.datetime.isoformat() for sample in result] == [
        "2026-01-01T00:00:00+01:00",
        "2026-02-01T00:00:00+01:00",
    ]
    assert _sample_temperatures(result) == [15.0, None]


def test_missing_and_non_finite_values_are_ignored_in_averages() -> None:
    start = parse_iso_datetime("2026-07-01T12:00:00")
    end = parse_iso_datetime("2026-07-01T13:00:00")
    samples = [
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T12:10:00"),
            temperature=None,
            pressure=1000.0,
        ),
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T12:20:00"),
            temperature=10.0,
            pressure=float("nan"),
        ),
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T12:30:00"),
            temperature=20.0,
            pressure=float("inf"),
        ),
    ]

    result = aggregate_samples(
        samples, start, end, Aggregation.HOURLY, ALL_FIELDS
    )

    assert result[0].temperature == 15.0
    assert result[0].pressure == 1000.0
    assert result[0].wind_speed is None


def test_partial_first_bucket_only_uses_samples_inside_requested_range() -> None:
    start = parse_iso_datetime("2026-07-01T00:30:00")
    end = parse_iso_datetime("2026-07-01T02:00:00")
    samples = [
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T00:10:00"),
            temperature=100.0,
        ),
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T00:40:00"),
            temperature=10.0,
        ),
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T01:20:00"),
            temperature=20.0,
        ),
    ]

    result = aggregate_samples(
        samples,
        start,
        end,
        Aggregation.HOURLY,
        (WeatherField.TEMPERATURE,),
    )

    assert [sample.datetime.isoformat() for sample in result] == [
        "2026-07-01T00:00:00+02:00",
        "2026-07-01T01:00:00+02:00",
    ]
    assert _sample_temperatures(result) == [10.0, 20.0]


def test_empty_range_returns_no_samples() -> None:
    same_instant = parse_iso_datetime("2026-07-01T12:00:00")
    assert (
        aggregate_samples(
            [],
            same_instant,
            same_instant,
            Aggregation.HOURLY,
            ALL_FIELDS,
        )
        == []
    )
