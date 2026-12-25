"""Aggregation of weather samples into Europe/Madrid local intervals."""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum

from app.core.exceptions import ErrorMessage, InvalidInputError
from app.domain.timezones import (
    MADRID,
    UTC,
    madrid_day_start,
    madrid_hour_start,
    madrid_month_start,
    next_madrid_day_start,
    to_madrid,
)


class Aggregation(StrEnum):
    """Supported aggregation modes."""

    NONE = "none"
    HOURLY = "hourly"
    DAILY = "daily"
    MONTHLY = "monthly"


class WeatherField(StrEnum):
    """Weather fields that clients may request."""

    TEMPERATURE = "temperature"
    PRESSURE = "pressure"
    WIND_SPEED = "wind_speed"


ALL_FIELDS: tuple[WeatherField, ...] = tuple(WeatherField)
_INTERVAL_AGGREGATIONS = {Aggregation.HOURLY, Aggregation.DAILY, Aggregation.MONTHLY}


@dataclass(frozen=True, slots=True)
class WeatherSample:
    """Single measurement normalized to Europe/Madrid."""

    datetime: datetime
    temperature: float | None = None
    pressure: float | None = None
    wind_speed: float | None = None


def _as_utc(datetime_value: datetime) -> datetime:
    """Return the UTC instant; safe for comparing repeated DST hours."""
    return datetime_value.astimezone(UTC)


def _floor_interval_start(
    datetime_value: datetime, aggregation: Aggregation
) -> datetime:
    """Return the local start label of the interval containing the instant."""
    match aggregation:
        case Aggregation.HOURLY:
            return madrid_hour_start(datetime_value)
        case Aggregation.DAILY:
            return madrid_day_start(datetime_value)
        case Aggregation.MONTHLY:
            return madrid_month_start(datetime_value)
        case _:
            raise InvalidInputError(ErrorMessage.AGGREGATION_NO_INTERVALS)


def _next_interval_start(current_start: datetime, aggregation: Aggregation) -> datetime:
    """Return the next local interval start, handling 23/25-hour DST days."""
    match aggregation:
        case Aggregation.HOURLY:
            return (_as_utc(current_start) + timedelta(hours=1)).astimezone(MADRID)
        case Aggregation.DAILY:
            return next_madrid_day_start(current_start)
        case Aggregation.MONTHLY:
            local_month_start = madrid_month_start(current_start)
            next_month_start = (
                date(local_month_start.year + 1, 1, 1)
                if local_month_start.month == 12
                else date(local_month_start.year, local_month_start.month + 1, 1)
            )
            return datetime(
                next_month_start.year,
                next_month_start.month,
                next_month_start.day,
                tzinfo=MADRID,
            )
        case _:
            raise InvalidInputError(ErrorMessage.AGGREGATION_NO_INTERVALS)


def _iter_interval_labels(
    start: datetime, end: datetime, aggregation: Aggregation
) -> Iterator[datetime]:
    """Yield every local interval start overlapping the [start, end) range."""
    current_interval_start = _floor_interval_start(start, aggregation)
    end_utc = _as_utc(end)
    while _as_utc(current_interval_start) < end_utc:
        yield current_interval_start
        current_interval_start = _next_interval_start(current_interval_start, aggregation)


def _normalize_samples(samples: Sequence[WeatherSample]) -> list[WeatherSample]:
    """Force sample datetimes to Europe/Madrid and sort by UTC instant."""
    normalized_samples = [
        WeatherSample(
            datetime=to_madrid(sample.datetime),
            temperature=sample.temperature,
            pressure=sample.pressure,
            wind_speed=sample.wind_speed,
        )
        for sample in samples
    ]
    normalized_samples.sort(key=lambda sample: _as_utc(sample.datetime))
    return normalized_samples


def _select_fields(
    sample: WeatherSample, fields: Sequence[WeatherField]
) -> WeatherSample:
    """Return a copy of the sample containing only the requested fields."""
    selected_values = {
        field.value: getattr(sample, field.value) for field in fields
    }
    return WeatherSample(datetime=sample.datetime, **selected_values)


def _aggregate_none(
    samples: Sequence[WeatherSample], fields: Sequence[WeatherField]
) -> list[WeatherSample]:
    """Return every sample in range without aggregation."""
    return [_select_fields(sample, fields) for sample in samples]


def _is_usable(measurement_value: float | None) -> bool:
    """Ignore missing and non-finite measurements."""
    return measurement_value is not None and math.isfinite(measurement_value)


def _accumulate(
    field_sums: dict[WeatherField, float],
    field_counts: dict[WeatherField, int],
    sample: WeatherSample,
    fields: Sequence[WeatherField],
) -> None:
    """Add one sample's requested values to its interval accumulators."""
    for field in fields:
        measurement_value = getattr(sample, field.value)
        if _is_usable(measurement_value):
            field_sums[field] += measurement_value
            field_counts[field] += 1


def _average(
    field_sums: dict[WeatherField, float],
    field_counts: dict[WeatherField, int],
) -> dict[str, float | None]:
    """Return means, or None for fields with no usable values."""
    return {
        field.value: (
            field_sums[field] / field_counts[field] if field_counts[field] else None
        )
        for field in field_sums
    }


def _filter_samples_in_range(
    samples: Sequence[WeatherSample],
    start_madrid: datetime,
    end_madrid: datetime,
) -> list[WeatherSample]:
    """Normalize samples and keep only those inside the [start, end) range."""
    start_utc = _as_utc(start_madrid)
    end_utc = _as_utc(end_madrid)
    normalized_samples = _normalize_samples(samples)
    return [
        sample
        for sample in normalized_samples
        if start_utc <= _as_utc(sample.datetime) < end_utc
    ]


def _aggregate_intervals(
    samples_in_range: list[WeatherSample],
    start_madrid: datetime,
    end_madrid: datetime,
    aggregation: Aggregation,
    requested_fields: tuple[WeatherField, ...],
) -> list[WeatherSample]:
    """Group in-range samples into local interval buckets and average them."""
    interval_labels = list(
        _iter_interval_labels(start_madrid, end_madrid, aggregation)
    )
    label_index = {
        _as_utc(interval_label): index
        for index, interval_label in enumerate(interval_labels)
    }
    field_sums = [
        {field: 0.0 for field in requested_fields} for _ in interval_labels
    ]
    field_counts = [
        {field: 0 for field in requested_fields} for _ in interval_labels
    ]

    for sample in samples_in_range:
        bucket_label = _floor_interval_start(sample.datetime, aggregation)
        bucket_index = label_index.get(_as_utc(bucket_label))
        if bucket_index is not None:
            _accumulate(
                field_sums[bucket_index],
                field_counts[bucket_index],
                sample,
                requested_fields,
            )

    return [
        WeatherSample(
            datetime=interval_label,
            **_average(field_sums[bucket_index], field_counts[bucket_index]),
        )
        for bucket_index, interval_label in enumerate(interval_labels)
    ]


def aggregate_samples(
    samples: Sequence[WeatherSample],
    start: datetime,
    end: datetime,
    aggregation: Aggregation,
    fields: Sequence[WeatherField],
) -> list[WeatherSample]:
    """Filter samples to [start, end) and aggregate them per local interval.

    Buckets follow Europe/Madrid wall-clock boundaries. Empty buckets are
    emitted with None values for fields without measurements. Samples and
    bounds are compared in UTC so repeated fall-back hours stay distinct.
    """
    start_madrid = to_madrid(start)
    end_madrid = to_madrid(end)
    if _as_utc(start_madrid) >= _as_utc(end_madrid):
        return []

    requested_fields = tuple(fields) or ALL_FIELDS
    samples_in_range = _filter_samples_in_range(samples, start_madrid, end_madrid)
    if aggregation == Aggregation.NONE:
        return _aggregate_none(samples_in_range, requested_fields)
    if aggregation not in _INTERVAL_AGGREGATIONS:
        raise InvalidInputError(ErrorMessage.UNSUPPORTED_AGGREGATION)
    return _aggregate_intervals(
        samples_in_range,
        start_madrid,
        end_madrid,
        aggregation,
        requested_fields,
    )
