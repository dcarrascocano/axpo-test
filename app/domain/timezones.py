"""Timezone helpers centered on Europe/Madrid and safe across DST changes."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.exceptions import ErrorMessage, InvalidInputError

__all__ = [
    "MADRID",
    "UTC",
    "is_aware",
    "madrid_day_start",
    "madrid_hour_start",
    "madrid_month_start",
    "next_madrid_day_start",
    "parse_input_datetime",
    "parse_iso_datetime",
    "to_madrid",
]

MADRID = ZoneInfo("Europe/Madrid")

_ISO_INPUT_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?$"
)


def is_aware(datetime_value: datetime) -> bool:
    """Return True when the datetime carries a usable UTC offset."""
    return datetime_value.tzinfo is not None and datetime_value.utcoffset() is not None


def to_madrid(datetime_value: datetime) -> datetime:
    """Convert an aware datetime to Europe/Madrid (same instant)."""
    if not is_aware(datetime_value):
        raise InvalidInputError(ErrorMessage.DATETIME_AWARE)
    return datetime_value.astimezone(MADRID)


def _interpret_madrid_local(naive_datetime: datetime) -> datetime:
    """Attach Europe/Madrid to a naive datetime, rejecting non-existent times.

    Ambiguous wall times (fall-back) resolve to their first occurrence (fold=0).
    """
    local_datetime = naive_datetime.replace(tzinfo=MADRID, fold=0)
    roundtrip_datetime = local_datetime.astimezone(UTC).astimezone(MADRID)
    if roundtrip_datetime.replace(tzinfo=None) != naive_datetime:
        raise InvalidInputError(ErrorMessage.LOCAL_TIME_NONEXISTENT)
    return local_datetime


def parse_iso_datetime(raw_datetime: str) -> datetime:
    """Parse a strict ISO 8601 timestamp and normalize it to Europe/Madrid.

    Inputs without an offset are interpreted as Europe/Madrid local time.
    Inputs with an offset keep their instant and are converted to Madrid.
    """
    if not isinstance(raw_datetime, str):
        raise InvalidInputError(ErrorMessage.ISO_STRING_REQUIRED)
    datetime_text = raw_datetime.strip()
    if not _ISO_INPUT_RE.match(datetime_text):
        raise InvalidInputError(ErrorMessage.ISO_FORMAT)
    try:
        parsed_datetime = datetime.fromisoformat(datetime_text)
    except ValueError as parse_error:
        raise InvalidInputError(ErrorMessage.ISO_INVALID) from parse_error

    if not is_aware(parsed_datetime):
        return _interpret_madrid_local(parsed_datetime)
    return parsed_datetime.astimezone(MADRID)


def parse_input_datetime(input_value: object) -> datetime:
    """Accept a datetime or ISO string and return an aware Europe/Madrid datetime."""
    if isinstance(input_value, datetime):
        if is_aware(input_value):
            return input_value.astimezone(MADRID)
        return _interpret_madrid_local(input_value)
    if isinstance(input_value, str):
        return parse_iso_datetime(input_value)
    raise InvalidInputError(ErrorMessage.EXPECTED_ISO)


def madrid_day_start(datetime_value: datetime) -> datetime:
    """Return local midnight of the Europe/Madrid day containing the instant."""
    local_datetime = to_madrid(datetime_value)
    return local_datetime.replace(hour=0, minute=0, second=0, microsecond=0, fold=0)


def next_madrid_day_start(day_start: datetime) -> datetime:
    """Return the next local midnight, correctly spanning 23 or 25 hour days."""
    local_day: date = madrid_day_start(day_start).date()
    next_local_day: date = local_day + timedelta(days=1)
    return datetime.combine(next_local_day, time.min, tzinfo=MADRID)


def madrid_hour_start(datetime_value: datetime) -> datetime:
    """Return the start of the local hour, keeping fold for repeated hours."""
    local_datetime = to_madrid(datetime_value)
    return local_datetime.replace(minute=0, second=0, microsecond=0)


def madrid_month_start(datetime_value: datetime) -> datetime:
    """Return local midnight of the first day of the Europe/Madrid month."""
    local_datetime = to_madrid(datetime_value)
    return local_datetime.replace(
        day=1, hour=0, minute=0, second=0, microsecond=0, fold=0
    )
