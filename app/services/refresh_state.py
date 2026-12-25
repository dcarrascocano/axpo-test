"""SQL-backed shared refresh state for multi-worker cooldown coordination."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker
from sqlalchemy.sql.dml import Insert

from app.core.exceptions import DataStoreError
from app.core.logging import get_logger
from app.models.refresh_state import RefreshState
from app.services.sql_store import create_sql_engine

logger = get_logger(__name__)


class RefreshStateStore(Protocol):
    """Structural contract for shared refresh state persistence."""

    async def get_last_successful_refresh(self, state_name: str) -> datetime | None: ...

    async def set_last_successful_refresh(
        self, state_name: str, moment: datetime
    ) -> None: ...

    async def aclose(self) -> None: ...


def _normalize_utc(stored_datetime: datetime) -> datetime:
    """SQLite returns naive datetimes; normalize to aware UTC."""
    if stored_datetime.tzinfo is None:
        return stored_datetime.replace(tzinfo=UTC)
    return stored_datetime.astimezone(UTC)


class SqlRefreshState:
    """Persist last successful refresh timestamp in SQL."""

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

    async def get_last_successful_refresh(self, state_name: str) -> datetime | None:
        """Read the last successful refresh timestamp, if any."""
        try:
            async with self._session_factory() as session:
                refresh_state = await session.get(RefreshState, state_name)
            if refresh_state is None:
                return None
            return _normalize_utc(refresh_state.last_successful_refresh_at)
        except SQLAlchemyError as database_error:
            logger.error("Refresh state read failed for %s", state_name)
            raise DataStoreError() from database_error

    def _upsert_statement(self, values: dict[str, object]) -> Insert:
        """Build dialect-specific INSERT ... ON CONFLICT DO UPDATE."""
        insert_statement: Insert
        if self._dialect_name == "postgresql":
            insert_statement = postgresql_insert(RefreshState).values(**values)
        elif self._dialect_name == "sqlite":
            insert_statement = sqlite_insert(RefreshState).values(**values)
        else:
            raise DataStoreError()
        return insert_statement.on_conflict_do_update(
            index_elements=[RefreshState.state_name],
            set_={
                "last_successful_refresh_at": values["last_successful_refresh_at"],
                "updated_at": func.now(),
            },
        )

    async def set_last_successful_refresh(
        self, state_name: str, moment: datetime
    ) -> None:
        """Store the last successful refresh timestamp atomically."""
        values: dict[str, object] = {
            "state_name": state_name,
            "last_successful_refresh_at": moment.astimezone(UTC),
        }
        try:
            statement = self._upsert_statement(values)
            async with self._session_factory() as session:
                await session.execute(statement)
                await session.commit()
        except SQLAlchemyError as database_error:
            logger.error("Refresh state write failed for %s", state_name)
            raise DataStoreError() from database_error

    async def aclose(self) -> None:
        """Dispose the engine when owned by this store."""
        if self._owns_engine:
            await self._engine.dispose()
