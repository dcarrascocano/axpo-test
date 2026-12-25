"""SQLAlchemy async implementation of the DataStore interface."""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import delete, func
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.sql.dml import Insert

from app.core.exceptions import DataStoreError, ErrorMessage
from app.core.logging import get_logger
from app.domain.aggregation import WeatherSample
from app.domain.mapping import StationDataset
from app.domain.timezones import parse_input_datetime
from app.models.weather_block import WeatherBlock
from app.services.cache import CacheEntry, DataStore

logger = get_logger(__name__)


def create_sql_engine(database_url: str) -> AsyncEngine:
    """Create an async engine, keeping SQLite in-memory databases shared."""
    if ":memory:" in database_url:
        return create_async_engine(
            database_url,
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
    return create_async_engine(database_url, pool_pre_ping=True)


def _sample_to_payload(sample: WeatherSample) -> dict[str, object]:
    """Serialize one sample to JSON-compatible primitives."""
    return {
        "datetime": sample.datetime.isoformat(),
        "temperature": sample.temperature,
        "pressure": sample.pressure,
        "wind_speed": sample.wind_speed,
    }


def _sample_from_payload(raw_sample: object) -> WeatherSample:
    """Deserialize one sample from stored JSON."""
    if not isinstance(raw_sample, dict):
        raise TypeError(ErrorMessage.STORED_CACHE_PAYLOAD_INVALID)
    timestamp_value = raw_sample.get("datetime")
    if not isinstance(timestamp_value, str):
        raise TypeError(ErrorMessage.STORED_CACHE_PAYLOAD_INVALID)
    return WeatherSample(
        datetime=parse_input_datetime(timestamp_value),
        temperature=_optional_float(raw_sample.get("temperature")),
        pressure=_optional_float(raw_sample.get("pressure")),
        wind_speed=_optional_float(raw_sample.get("wind_speed")),
    )


def _optional_float(raw_value: object) -> float | None:
    """Convert a stored numeric value to float or None."""
    if raw_value is None:
        return None
    if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
        raise TypeError(ErrorMessage.STORED_CACHE_PAYLOAD_INVALID)
    return float(raw_value)


def _normalize_fetched_at(stored_datetime: datetime) -> datetime:
    """SQLite drops tzinfo; normalize stored timestamps to aware UTC."""
    if stored_datetime.tzinfo is None:
        return stored_datetime.replace(tzinfo=UTC)
    return stored_datetime.astimezone(UTC)


def _decode_block(weather_block: WeatherBlock) -> CacheEntry:
    """Rebuild a CacheEntry from an ORM row."""
    raw_samples = weather_block.samples_payload
    if not isinstance(raw_samples, list):
        raise TypeError(ErrorMessage.STORED_CACHE_PAYLOAD_INVALID)
    samples = tuple(_sample_from_payload(raw_sample) for raw_sample in raw_samples)
    dataset = StationDataset(
        station_id=weather_block.station_id,
        station=weather_block.station_name,
        samples=samples,
    )
    return CacheEntry(
        dataset=dataset,
        fetched_at=_normalize_fetched_at(weather_block.fetched_at),
    )


class SqlDataStore(DataStore):
    """Persist station/day cache blocks in SQL (PostgreSQL or SQLite async)."""

    def __init__(
        self,
        database_url: str | None = None,
        *,
        engine: AsyncEngine | None = None,
    ) -> None:
        if engine is None and not database_url:
            raise DataStoreError()
        self._owns_engine = engine is None
        self._engine = engine or create_sql_engine(database_url or "")
        self._dialect_name = self._engine.dialect.name
        self._session_factory = async_sessionmaker(
            self._engine,
            expire_on_commit=False,
        )

    async def get(self, station_id: str, local_day: date) -> CacheEntry | None:
        """Fetch one cached block by primary key."""
        try:
            async with self._session_factory() as session:
                weather_block = await session.get(
                    WeatherBlock,
                    (station_id, local_day),
                )
            if weather_block is None:
                return None
            return _decode_block(weather_block)
        except SQLAlchemyError as database_error:
            logger.error("SQL cache read failed for station=%s day=%s", station_id, local_day)
            raise DataStoreError() from database_error
        except (TypeError, ValueError) as decode_error:
            logger.warning(
                "Ignoring corrupted cached block station=%s day=%s: %s",
                station_id,
                local_day,
                decode_error,
            )
            return None

    def _upsert_statement(self, values: dict[str, object]) -> Insert:
        """Build a dialect-specific INSERT ... ON CONFLICT DO UPDATE statement."""
        insert_statement: Insert
        if self._dialect_name == "postgresql":
            insert_statement = postgresql_insert(WeatherBlock).values(**values)
        elif self._dialect_name == "sqlite":
            insert_statement = sqlite_insert(WeatherBlock).values(**values)
        else:
            raise DataStoreError()
        return insert_statement.on_conflict_do_update(
            index_elements=[WeatherBlock.station_id, WeatherBlock.local_day],
            set_={
                "station_name": values["station_name"],
                "samples_payload": values["samples_payload"],
                "fetched_at": values["fetched_at"],
                "updated_at": func.now(),
            },
        )

    async def set(
        self, station_id: str, local_day: date, cache_entry: CacheEntry
    ) -> None:
        """Insert or update one cached block atomically."""
        values: dict[str, object] = {
            "station_id": station_id,
            "local_day": local_day,
            "station_name": cache_entry.dataset.station,
            "samples_payload": [
                _sample_to_payload(sample) for sample in cache_entry.dataset.samples
            ],
            "fetched_at": cache_entry.fetched_at.astimezone(UTC),
        }
        try:
            statement = self._upsert_statement(values)
            async with self._session_factory() as session:
                await session.execute(statement)
                await session.commit()
        except SQLAlchemyError as database_error:
            logger.error("SQL cache write failed for station=%s day=%s", station_id, local_day)
            raise DataStoreError() from database_error

    async def clear(self) -> None:
        """Delete every cached weather block."""
        try:
            async with self._session_factory() as session:
                await session.execute(delete(WeatherBlock))
                await session.commit()
        except SQLAlchemyError as database_error:
            logger.error("SQL cache clear failed")
            raise DataStoreError() from database_error

    async def aclose(self) -> None:
        """Dispose the engine when owned by this store."""
        if self._owns_engine:
            await self._engine.dispose()
