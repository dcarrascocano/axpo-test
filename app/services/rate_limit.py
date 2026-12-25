"""SQL-backed shared rate limiter (fixed one-minute windows)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, cast

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.core.exceptions import DataStoreError
from app.core.logging import get_logger
from app.models.rate_limit_counter import RateLimitCounter
from app.services.sql_store import create_sql_engine

logger = get_logger(__name__)


class RateLimiter(Protocol):
    """Structural contract for request rate limiters."""

    async def allow(self, bucket_key: str, limit: int) -> bool: ...

    async def aclose(self) -> None: ...


class SqlRateLimiter:
    """Fixed-minute counter per bucket, atomic and shared through SQL."""

    def __init__(
        self,
        database_url: str | None = None,
        *,
        engine: AsyncEngine | None = None,
        clock: Callable[[], datetime] | None = None,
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
        self._clock = clock or (lambda: datetime.now(UTC))

    def _current_utc(self) -> datetime:
        current_time = self._clock()
        if current_time.tzinfo is None:
            return current_time.replace(tzinfo=UTC)
        return current_time.astimezone(UTC)

    def _insert_statement(self, values: dict[str, object]) -> Any:
        """Build dialect-specific INSERT ... ON CONFLICT DO UPDATE."""
        insert_statement: Any
        if self._dialect_name == "postgresql":
            insert_statement = postgresql_insert(RateLimitCounter).values(**values)
        elif self._dialect_name == "sqlite":
            insert_statement = sqlite_insert(RateLimitCounter).values(**values)
        else:
            raise DataStoreError()
        return insert_statement.on_conflict_do_update(
            index_elements=[RateLimitCounter.bucket_key],
            set_={
                "request_count": RateLimitCounter.request_count + 1,
                "updated_at": values["updated_at"],
            },
        )

    async def allow(self, bucket_key: str, limit: int) -> bool:
        """Increment the current minute window and return whether within limit."""
        if limit <= 0:
            return True
        now = self._current_utc()
        window_start = now.replace(second=0, microsecond=0)
        storage_key = f"{bucket_key}:{int(window_start.timestamp())}"
        values: dict[str, object] = {
            "bucket_key": storage_key,
            "window_start": window_start,
            "request_count": 1,
            "updated_at": now,
        }
        try:
            statement = self._insert_statement(values).returning(
                RateLimitCounter.request_count
            )
            async with self._session_factory() as session:
                result = cast(Any, await session.execute(statement))
                request_count = int(result.scalar_one())
                await session.execute(
                    delete(RateLimitCounter).where(
                        RateLimitCounter.window_start
                        < window_start - timedelta(minutes=5)
                    )
                )
                await session.commit()
                return request_count <= limit
        except SQLAlchemyError as database_error:
            logger.error("Rate limit check failed for %s", bucket_key)
            raise DataStoreError() from database_error

    async def aclose(self) -> None:
        """Dispose the engine when owned by this limiter."""
        if self._owns_engine:
            await self._engine.dispose()
