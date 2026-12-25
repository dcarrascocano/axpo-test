"""Tests for the weather application service orchestration."""

from __future__ import annotations

from datetime import datetime

import pytest

from app.core.exceptions import (
    AemetUnavailableError,
    ErrorCode,
    StationNotFoundError,
)
from app.domain.aggregation import Aggregation, WeatherField, WeatherSample
from app.domain.mapping import StationDataset
from app.domain.timezones import parse_iso_datetime
from app.schemas.weather import WeatherQuery
from app.services.weather_service import WeatherService


class FakeWeatherCache:
    """Cache double returning predefined station datasets."""

    def __init__(self, datasets: dict[str, StationDataset]) -> None:
        self.datasets = datasets
        self.calls: list[tuple[str, datetime, datetime]] = []

    async def get_range(
        self, station_id: str, start: datetime, end: datetime
    ) -> StationDataset:
        self.calls.append((station_id, start, end))
        if isinstance(self.datasets.get(station_id), Exception):
            raise self.datasets[station_id]
        return self.datasets[station_id]


def _dataset(station_id: str, station: str, samples: list[WeatherSample]) -> StationDataset:
    return StationDataset(
        station_id=station_id,
        station=station,
        samples=tuple(samples),
    )


async def test_get_weather_data_returns_station_order_and_selected_fields() -> None:
    juan_carlos_samples = [
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T12:10:00"),
            temperature=10.0,
            pressure=1000.0,
            wind_speed=1.0,
        ),
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T12:40:00"),
            temperature=20.0,
            pressure=1010.0,
            wind_speed=3.0,
        ),
    ]
    gabriel_samples = [
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T12:15:00"),
            temperature=5.0,
            pressure=990.0,
            wind_speed=2.0,
        )
    ]
    cache = FakeWeatherCache(
        {
            "89064": _dataset("89064", "JUAN CARLOS I", juan_carlos_samples),
            "89070": _dataset("89070", "GABRIEL DE CASTILLA", gabriel_samples),
        }
    )
    service = WeatherService(cache)  # type: ignore[arg-type]
    query = WeatherQuery(
        start="2026-07-01T12:00:00",
        end="2026-07-01T13:00:00",
        stations=("89064", "89070"),
        aggregation=Aggregation.HOURLY,
        fields=(WeatherField.TEMPERATURE,),
    )

    response = await service.get_weather_data(query)

    assert [result.station for result in response.results] == [
        "JUAN CARLOS I",
        "GABRIEL DE CASTILLA",
    ]
    first_station, second_station = response.results
    assert [record.temperature for record in first_station.data] == [15.0]
    assert [record.temperature for record in second_station.data] == [5.0]
    dumped_record = first_station.data[0].model_dump(
        mode="json", exclude_unset=True
    )
    assert dumped_record == {
        "datetime": "2026-07-01T12:00:00+02:00",
        "temperature": 15.0,
    }
    assert [call[0] for call in cache.calls] == ["89064", "89070"]
    assert cache.calls[0][1] == query.start
    assert cache.calls[0][2] == query.end


async def test_get_weather_data_keeps_explicit_null_for_empty_intervals() -> None:
    cache = FakeWeatherCache(
        {"89064": _dataset("89064", "JUAN CARLOS I", [])}
    )
    service = WeatherService(cache)  # type: ignore[arg-type]
    query = WeatherQuery(
        start="2026-07-01T12:00:00",
        end="2026-07-01T13:00:00",
        stations=("89064",),
        aggregation=Aggregation.HOURLY,
        fields=(WeatherField.TEMPERATURE, WeatherField.PRESSURE),
    )

    response = await service.get_weather_data(query)

    record = response.results[0].data[0]
    assert record.model_fields_set == {"datetime", "temperature", "pressure"}
    assert record.model_dump(mode="json", exclude_unset=True) == {
        "datetime": "2026-07-01T12:00:00+02:00",
        "temperature": None,
        "pressure": None,
    }


async def test_get_weather_data_none_aggregation_filters_range_and_fields() -> None:
    samples = [
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T11:50:00"),
            temperature=1.0,
            wind_speed=9.0,
        ),
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T12:10:00"),
            temperature=2.0,
            wind_speed=4.0,
        ),
        WeatherSample(
            datetime=parse_iso_datetime("2026-07-01T13:00:00"),
            temperature=3.0,
            wind_speed=8.0,
        ),
    ]
    cache = FakeWeatherCache(
        {"89064": _dataset("89064", "JUAN CARLOS I", samples)}
    )
    service = WeatherService(cache)  # type: ignore[arg-type]
    query = WeatherQuery(
        start="2026-07-01T12:00:00",
        end="2026-07-01T13:00:00",
        stations=("89064",),
        aggregation=Aggregation.NONE,
        fields=(WeatherField.WIND_SPEED,),
    )

    response = await service.get_weather_data(query)

    data = response.results[0].data
    assert len(data) == 1
    assert data[0].model_dump(mode="json", exclude_unset=True) == {
        "datetime": "2026-07-01T12:10:00+02:00",
        "wind_speed": 4.0,
    }


async def test_get_weather_data_propagates_cache_errors_when_all_stations_fail() -> None:
    cache = FakeWeatherCache({"89064": AemetUnavailableError()})  # type: ignore[dict-item]
    service = WeatherService(cache)  # type: ignore[arg-type]
    query = WeatherQuery(
        start="2026-07-01T12:00:00",
        end="2026-07-01T13:00:00",
        stations=("89064",),
    )

    with pytest.raises(AemetUnavailableError):
        await service.get_weather_data(query)


async def test_get_weather_data_returns_partial_results_when_one_station_fails() -> None:
    dataset = _dataset(
        "89064",
        "JUAN CARLOS I",
        [
            WeatherSample(
                datetime=parse_iso_datetime("2026-07-01T12:10:00"),
                temperature=1.0,
            )
        ],
    )
    cache = FakeWeatherCache(
        {
            "89064": dataset,
            "89070": AemetUnavailableError(),  # type: ignore[dict-item]
        }
    )
    service = WeatherService(cache)  # type: ignore[arg-type]
    query = WeatherQuery(
        start="2026-07-01T12:00:00",
        end="2026-07-01T13:00:00",
        stations=("89064", "89070"),
        aggregation=Aggregation.HOURLY,
        fields=(WeatherField.TEMPERATURE,),
    )

    response = await service.get_weather_data(query)

    assert [result.station for result in response.results] == ["JUAN CARLOS I", "89070"]
    successful_station, failed_station = response.results
    assert [record.temperature for record in successful_station.data] == [1.0]
    assert successful_station.error is None
    assert failed_station.data == []
    assert failed_station.error is not None
    assert failed_station.error.code == "aemet_unavailable"
    assert failed_station.model_dump(mode="json", exclude_unset=True) == {
        "station": "89070",
        "data": [],
        "error": {
            "code": "aemet_unavailable",
            "message": "AEMET service unavailable",
        },
    }
    assert "error" not in successful_station.model_dump(mode="json", exclude_unset=True)


async def test_get_weather_data_raises_first_error_when_every_station_fails() -> None:
    cache = FakeWeatherCache(
        {
            "89064": AemetUnavailableError(),  # type: ignore[dict-item]
            "89070": AemetUnavailableError(),  # type: ignore[dict-item]
        }
    )
    service = WeatherService(cache)  # type: ignore[arg-type]
    query = WeatherQuery(
        start="2026-07-01T12:00:00",
        end="2026-07-01T13:00:00",
        stations=("89064", "89070"),
    )

    with pytest.raises(AemetUnavailableError):
        await service.get_weather_data(query)


async def test_get_weather_data_unknown_station_raises_station_not_found() -> None:
    cache = FakeWeatherCache({})
    service = WeatherService(cache)  # type: ignore[arg-type]
    query = WeatherQuery(
        start="2026-07-01T12:00:00",
        end="2026-07-01T13:00:00",
        stations=("999999",),
    )

    with pytest.raises(StationNotFoundError) as raised_error:
        await service.get_weather_data(query)

    assert raised_error.value.code == ErrorCode.STATION_NOT_FOUND
    assert raised_error.value.message == "Unknown station: 999999"
    assert cache.calls == []


async def test_get_weather_data_unknown_station_returns_partial_error() -> None:
    dataset = _dataset(
        "89064",
        "JUAN CARLOS I",
        [
            WeatherSample(
                datetime=parse_iso_datetime("2026-07-01T12:10:00"),
                temperature=1.0,
            )
        ],
    )
    cache = FakeWeatherCache({"89064": dataset})
    service = WeatherService(cache)  # type: ignore[arg-type]
    query = WeatherQuery(
        start="2026-07-01T12:00:00",
        end="2026-07-01T13:00:00",
        stations=("89064", "999999"),
        aggregation=Aggregation.HOURLY,
        fields=(WeatherField.TEMPERATURE,),
    )

    response = await service.get_weather_data(query)

    assert response.results[0].station == "JUAN CARLOS I"
    assert response.results[1].station == "999999"
    assert response.results[1].data == []
    assert response.results[1].error is not None
    assert response.results[1].error.code == ErrorCode.STATION_NOT_FOUND.value
    assert response.results[1].error.message == "Unknown station: 999999"
    assert [call[0] for call in cache.calls] == ["89064"]
