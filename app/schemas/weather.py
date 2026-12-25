"""Pydantic request and response models for the weather API."""

from __future__ import annotations

from datetime import datetime as DateTime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.exceptions import ErrorMessage, InvalidInputError
from app.domain.aggregation import ALL_FIELDS, Aggregation, WeatherField
from app.domain.stations import resolve_station_identifier
from app.domain.timezones import parse_input_datetime

MAX_STATIONS = 10


class WeatherQuery(BaseModel):
    """Validated and normalized query (datetimes in Europe/Madrid)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    start: DateTime
    end: DateTime
    stations: tuple[str, ...]
    aggregation: Aggregation = Aggregation.NONE
    fields: tuple[WeatherField, ...] = ALL_FIELDS

    @field_validator("start", "end", mode="before")
    @classmethod
    def parse_datetimes(cls, input_value: object) -> DateTime:
        """Parse ISO 8601 strings; without offset assume Madrid local time."""
        return parse_input_datetime(input_value)

    @field_validator("stations", mode="before")
    @classmethod
    def normalize_stations(cls, input_value: object) -> tuple[str, ...]:
        """Accept one or more station IDs, repeated or comma-separated."""
        raw_stations = input_value if isinstance(input_value, (list, tuple)) else [input_value]
        stations: list[str] = []
        for raw_station in raw_stations:
            if not isinstance(raw_station, str):
                raise InvalidInputError(ErrorMessage.STATIONS_STRINGS)
            for raw_identifier in raw_station.split(","):
                if not raw_identifier.strip():
                    continue
                station_identifier = resolve_station_identifier(raw_identifier)
                if not station_identifier.isalnum() or len(station_identifier) > 20:
                    raise InvalidInputError(
                        ErrorMessage.INVALID_STATION_ID.format(station=raw_identifier)
                    )
                if station_identifier not in stations:
                    stations.append(station_identifier)
        if not stations:
            raise InvalidInputError(ErrorMessage.STATION_REQUIRED)
        if len(stations) > MAX_STATIONS:
            raise InvalidInputError(
                ErrorMessage.MAX_STATIONS.format(max_stations=MAX_STATIONS)
            )
        return tuple(stations)

    @field_validator("fields", mode="before")
    @classmethod
    def normalize_fields(cls, input_value: object) -> tuple[WeatherField, ...]:
        """Return all fields when none are given and remove duplicates."""
        if input_value is None or input_value == [] or input_value == ():
            return ALL_FIELDS
        raw_fields = input_value if isinstance(input_value, (list, tuple)) else [input_value]
        field_names: list[str] = []
        for raw_field in raw_fields:
            if not isinstance(raw_field, str):
                raise InvalidInputError(ErrorMessage.FIELDS_STRINGS)
            for field_name in raw_field.split(","):
                field_name = field_name.strip()
                if field_name and field_name not in field_names:
                    field_names.append(field_name)
        if not field_names:
            return ALL_FIELDS
        validated_fields: list[WeatherField] = []
        for field_name in field_names:
            try:
                validated_fields.append(WeatherField(field_name))
            except ValueError as validation_error:
                raise InvalidInputError(
                    ErrorMessage.INVALID_FIELD.format(field=field_name)
                ) from validation_error
        return tuple(validated_fields)

    @model_validator(mode="after")
    def validate_range(self) -> WeatherQuery:
        """Reject inverted date ranges."""
        if self.end < self.start:
            raise InvalidInputError(ErrorMessage.END_BEFORE_START)
        return self


class WeatherRecord(BaseModel):
    """Measurement or aggregate at a local instant/interval."""

    datetime: DateTime = Field(
        ...,
        description="Timestamp in Europe/Madrid including UTC offset",
        examples=["2026-10-25T02:00:00+02:00", "2026-10-25T02:00:00+01:00"],
    )
    temperature: float | None = None
    pressure: float | None = None
    wind_speed: float | None = None


class StationError(BaseModel):
    """Safe error details for one failed station in partial responses."""

    code: str
    message: str


class StationData(BaseModel):
    """Time series for a single station (or its error in partial responses)."""

    station: str
    data: list[WeatherRecord]
    error: StationError | None = None


class WeatherResponse(BaseModel):
    """Full weather endpoint response."""

    aggregation: Aggregation
    results: list[StationData]
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "aggregation": "hourly",
                "results": [
                    {
                        "station": "JUAN CARLOS I",
                        "data": [
                            {
                                "datetime": "2026-10-25T02:00:00+02:00",
                                "temperature": -1.4,
                                "pressure": 987.2,
                            }
                        ],
                    }
                ],
            }
        }
    )
