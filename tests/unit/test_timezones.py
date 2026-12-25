"""Tests for Europe/Madrid parsing and DST-safe local boundaries."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core.exceptions import InvalidInputError
from app.domain.timezones import (
    madrid_day_start,
    madrid_hour_start,
    madrid_month_start,
    next_madrid_day_start,
    parse_input_datetime,
    parse_iso_datetime,
    to_madrid,
)


def test_parse_without_offset_uses_madrid_summer_time() -> None:
    parsed = parse_iso_datetime("2026-07-01T14:00:00")
    assert parsed.isoformat() == "2026-07-01T14:00:00+02:00"


def test_parse_without_offset_uses_madrid_winter_time() -> None:
    parsed = parse_iso_datetime("2026-01-15T14:00:00")
    assert parsed.isoformat() == "2026-01-15T14:00:00+01:00"


def test_parse_with_utc_offset_respects_instant_and_converts_to_madrid() -> None:
    parsed = parse_iso_datetime("2026-07-01T12:00:00+00:00")
    assert parsed.isoformat() == "2026-07-01T14:00:00+02:00"


def test_parse_accepts_z_suffix() -> None:
    parsed = parse_iso_datetime("2026-07-01T12:00:00Z")
    assert parsed.isoformat() == "2026-07-01T14:00:00+02:00"


def test_parse_rejects_non_iso_and_date_only_values() -> None:
    for invalid_value in ("", "2026-07-01", "01/07/2026 14:00:00", "not-a-date"):
        with pytest.raises(InvalidInputError):
            parse_iso_datetime(invalid_value)


def test_fall_back_ambiguous_local_time_resolves_to_first_occurrence() -> None:
    first_occurrence = parse_iso_datetime("2026-10-25T02:00:00")
    assert first_occurrence.isoformat() == "2026-10-25T02:00:00+02:00"
    assert first_occurrence.astimezone(UTC) == datetime(2026, 10, 25, 0, 0, tzinfo=UTC)


def test_fall_back_explicit_offset_selects_second_occurrence() -> None:
    second_occurrence = parse_iso_datetime("2026-10-25T02:00:00+01:00")
    assert second_occurrence.isoformat() == "2026-10-25T02:00:00+01:00"
    assert second_occurrence.astimezone(UTC) == datetime(2026, 10, 25, 1, 0, tzinfo=UTC)


def test_spring_forward_non_existent_local_time_is_rejected() -> None:
    with pytest.raises(InvalidInputError):
        parse_iso_datetime("2026-03-29T02:30:00")


def test_parse_input_datetime_accepts_naive_and_aware_datetime_objects() -> None:
    naive_result = parse_input_datetime(datetime(2026, 7, 1, 14, 0, 0))
    aware_result = parse_input_datetime(
        datetime(2026, 7, 1, 12, 0, 0, tzinfo=UTC)
    )
    assert naive_result.isoformat() == "2026-07-01T14:00:00+02:00"
    assert aware_result.isoformat() == "2026-07-01T14:00:00+02:00"


def test_to_madrid_rejects_naive_datetime() -> None:
    with pytest.raises(InvalidInputError):
        to_madrid(datetime(2026, 7, 1, 14, 0, 0))


def test_fall_back_day_has_25_hours() -> None:
    day_start = madrid_day_start(parse_iso_datetime("2026-10-25T12:00:00"))
    next_day_start = next_madrid_day_start(day_start)
    assert day_start.isoformat() == "2026-10-25T00:00:00+02:00"
    assert next_day_start.isoformat() == "2026-10-26T00:00:00+01:00"
    assert next_day_start.astimezone(UTC) - day_start.astimezone(UTC) == timedelta(
        hours=25
    )


def test_spring_forward_day_has_23_hours() -> None:
    day_start = madrid_day_start(parse_iso_datetime("2026-03-29T12:00:00"))
    next_day_start = next_madrid_day_start(day_start)
    assert day_start.isoformat() == "2026-03-29T00:00:00+01:00"
    assert next_day_start.isoformat() == "2026-03-30T00:00:00+02:00"
    assert next_day_start.astimezone(UTC) - day_start.astimezone(UTC) == timedelta(
        hours=23
    )


def test_madrid_hour_start_keeps_fold_for_repeated_hour() -> None:
    first_hour = madrid_hour_start(parse_iso_datetime("2026-10-25T02:59:00+02:00"))
    second_hour = madrid_hour_start(parse_iso_datetime("2026-10-25T02:59:00+01:00"))
    assert first_hour.isoformat() == "2026-10-25T02:00:00+02:00"
    assert second_hour.isoformat() == "2026-10-25T02:00:00+01:00"
    assert first_hour.astimezone(UTC) != second_hour.astimezone(UTC)


def test_madrid_month_start_rolls_over_in_december_and_new_year() -> None:
    december_start = madrid_month_start(parse_iso_datetime("2026-12-31T23:59:00"))
    january_start = madrid_month_start(parse_iso_datetime("2026-01-15T10:00:00"))
    assert december_start.isoformat() == "2026-12-01T00:00:00+01:00"
    assert january_start.isoformat() == "2026-01-01T00:00:00+01:00"
