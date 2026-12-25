"""Application service that builds weather responses from cached data."""

from __future__ import annotations

from app.core.exceptions import AppError, ErrorMessage, StationNotFoundError
from app.core.logging import get_logger
from app.domain.aggregation import aggregate_samples
from app.domain.mapping import StationDataset
from app.domain.stations import is_supported_station
from app.schemas.weather import (
    StationData,
    StationError,
    WeatherQuery,
    WeatherRecord,
    WeatherResponse,
)
from app.services.cache import WeatherCache

logger = get_logger(__name__)


class WeatherService:
    """Coordinates cache/aggregation and maps results to API schemas."""

    def __init__(self, weather_cache: WeatherCache) -> None:
        self._weather_cache = weather_cache

    def _build_records(
        self, dataset: StationDataset, query: WeatherQuery
    ) -> list[WeatherRecord]:
        """Aggregate one station dataset and keep only requested fields."""
        samples = aggregate_samples(
            dataset.samples,
            query.start,
            query.end,
            query.aggregation,
            query.fields,
        )
        records: list[WeatherRecord] = []
        for sample in samples:
            selected_values = {
                field.value: getattr(sample, field.value) for field in query.fields
            }
            records.append(
                WeatherRecord(datetime=sample.datetime, **selected_values)
            )
        return records

    async def get_weather_data(self, query: WeatherQuery) -> WeatherResponse:
        """Resolve every requested station and return the aggregated response."""
        logger.info(
            "Weather query aggregation=%s stations=%s fields=%s start=%s end=%s",
            query.aggregation.value,
            ",".join(query.stations),
            ",".join(field.value for field in query.fields),
            query.start.isoformat(),
            query.end.isoformat(),
        )
        station_results: list[StationData] = []
        station_failures: list[AppError] = []
        for station_id in query.stations:
            try:
                if not is_supported_station(station_id):
                    raise StationNotFoundError(
                        ErrorMessage.UNKNOWN_STATION.format(station=station_id)
                    )
                dataset = await self._weather_cache.get_range(
                    station_id,
                    query.start,
                    query.end,
                )
            except AppError as station_error:
                station_failures.append(station_error)
                logger.warning(
                    "Station failed station=%s code=%s: %s",
                    station_id,
                    station_error.code.value,
                    station_error.message,
                )
                station_results.append(
                    StationData(
                        station=station_id,
                        data=[],
                        error=StationError(
                            code=station_error.code.value,
                            message=station_error.message,
                        ),
                    )
                )
                continue
            station_results.append(
                StationData(
                    station=dataset.station,
                    data=self._build_records(dataset, query),
                )
            )

        if station_results and len(station_failures) == len(query.stations):
            raise station_failures[0]
        if station_failures:
            logger.info(
                "Partial response succeeded=%s failed=%s",
                len(query.stations) - len(station_failures),
                len(station_failures),
            )
        return WeatherResponse(
            aggregation=query.aggregation,
            results=station_results,
        )
