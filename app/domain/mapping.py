"""Mapping of raw AEMET Antarctic records to domain weather samples."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from app.core.exceptions import AemetResponseError, ErrorMessage
from app.core.logging import get_logger
from app.domain.aggregation import WeatherSample
from app.domain.timezones import MADRID, UTC

logger = get_logger(__name__)

_AEMET_FIELD_MAP = (
    ("temp", "temperature"),
    ("pres", "pressure"),
    ("vel", "wind_speed"),
)


@dataclass(frozen=True, slots=True)
class StationDataset:
    """Mapped samples and station display name for one AEMET station."""

    station_id: str
    station: str
    samples: tuple[WeatherSample, ...]


def _parse_number(raw_number: object) -> float | None:
    """Parse an AEMET numeric value (numbers or decimal strings) safely."""
    if raw_number is None or isinstance(raw_number, bool):
        return None
    if isinstance(raw_number, (int, float)):
        parsed_number = float(raw_number)
    elif isinstance(raw_number, str):
        numeric_text = raw_number.strip().replace(",", ".")
        if not numeric_text:
            return None
        try:
            parsed_number = float(numeric_text)
        except ValueError:
            return None
    else:
        return None
    return parsed_number if math.isfinite(parsed_number) else None


def _parse_aemet_timestamp(raw_timestamp: object) -> datetime | None:
    """Parse AEMET ``fhora`` values (UTC when naive) into Europe/Madrid."""
    if not isinstance(raw_timestamp, str) or not raw_timestamp.strip():
        return None
    timestamp_text = raw_timestamp.strip()
    if timestamp_text.endswith("UTC"):
        timestamp_text = timestamp_text[:-3].rstrip()
    if timestamp_text.endswith("Z"):
        timestamp_text = timestamp_text[:-1] + "+00:00"
    try:
        parsed_timestamp = datetime.fromisoformat(timestamp_text)
    except ValueError:
        return None
    if parsed_timestamp.tzinfo is None or parsed_timestamp.utcoffset() is None:
        parsed_timestamp = parsed_timestamp.replace(tzinfo=UTC)
    return parsed_timestamp.astimezone(MADRID)


def _extract_station_name(raw_records: list[object], station_id: str) -> str:
    """Return the first non-empty AEMET station name, falling back to its ID."""
    for raw_record in raw_records:
        if isinstance(raw_record, dict):
            station_name = raw_record.get("nombre")
            if isinstance(station_name, str) and station_name.strip():
                return station_name.strip()
    return station_id


def _map_record(raw_record: object, station_id: str) -> WeatherSample | None:
    """Map one AEMET record, returning None when it is malformed or undated."""
    if not isinstance(raw_record, dict):
        logger.warning("Skipping non-object AEMET record for station %s", station_id)
        return None
    sample_datetime = _parse_aemet_timestamp(raw_record.get("fhora"))
    if sample_datetime is None:
        logger.warning("Skipping AEMET record with invalid fhora for station %s", station_id)
        return None
    mapped_values = {
        domain_field: _parse_number(raw_record.get(aemet_field))
        for aemet_field, domain_field in _AEMET_FIELD_MAP
    }
    return WeatherSample(datetime=sample_datetime, **mapped_values)


def map_aemet_records(records: object, station_id: str) -> StationDataset:
    """Validate an AEMET payload and convert it to a sorted StationDataset."""
    if not isinstance(records, list):
        raise AemetResponseError(ErrorMessage.AEMET_BAD_PAYLOAD)

    station_name = _extract_station_name(records, station_id)
    samples = [
        sample
        for raw_record in records
        if (sample := _map_record(raw_record, station_id)) is not None
    ]
    samples.sort(key=lambda sample: sample.datetime.astimezone(UTC))
    return StationDataset(
        station_id=station_id,
        station=station_name,
        samples=tuple(samples),
    )
