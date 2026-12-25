"""Distributed refresh lock backed by SQL (PostgreSQL or SQLite async)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, cast

from sqlalchemy import delete, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker
from sqlalchemy.sql.dml import Insert

from app.core.exceptions import DataStoreError
from app.core.logging import get_logger
from app.models.refresh_lock import RefreshLock
from app.services.sql_store import create_sql_engine

logger = get_logger(__name__)


class LockManager(Protocol):
    """Structural contract for a distributed refresh lock."""

    async def acquire(
        self, lock_name: str, owner_token: str, ttl_seconds: int
    ) -> bool: ...

    async def release(self, lock_name: str, owner_token: str) -> None: ...

    async def aclose(self) -> None: ...


class SqlRefreshLock:
    """Acquire/release single-owner locks atomically in SQL."""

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

    def _insert_statement(self, values: dict[str, object]) -> Insert:
        """Build dialect-specific INSERT ... ON CONFLICT DO NOTHING."""
        insert_statement: Insert
        if self._dialect_name == "postgresql":
            insert_statement = postgresql_insert(RefreshLock).values(**values)
        elif self._dialect_name == "sqlite":
            insert_statement = sqlite_insert(RefreshLock).values(**values)
        else:
            raise DataStoreError()
        return insert_statement.on_conflict_do_nothing(
            index_elements=[RefreshLock.lock_name]
        )

    async def acquire(
        self, lock_name: str, owner_token: str, ttl_seconds: int
    ) -> bool:
        """Try to acquire the lock or steal it when the previous one expired."""
        acquired_at = datetime.now(UTC)
        expires_at = acquired_at + timedelta(seconds=max(0, ttl_seconds))
        values: dict[str, object] = {
            "lock_name": lock_name,
            "owner_token": owner_token,
            "acquired_at": acquired_at,
            "expires_at": expires_at,
        }
        try:
            async with self._session_factory() as session:
                insert_result = cast(
                    Any,
                    await session.execute(self._insert_statement(values)),
                )
                acquired = bool(insert_result.rowcount == 1)
                if not acquired:
                    update_result = cast(
                        Any,
                        await session.execute(
                            update(RefreshLock)
                            .where(
                                RefreshLock.lock_name == lock_name,
                                RefreshLock.expires_at <= acquired_at,
                            )
                            .values(
                                owner_token=owner_token,
                                acquired_at=acquired_at,
                                expires_at=expires_at,
                            )
                        ),
                    )
                    acquired = bool(update_result.rowcount == 1)
                await session.commit()
                return acquired
        except SQLAlchemyError as database_error:
            logger.error("Refresh lock acquire failed for %s", lock_name)
            raise DataStoreError() from database_error

    async def release(self, lock_name: str, owner_token: str) -> None:
        """Release the lock only when the caller still owns it."""
        try:
            async with self._session_factory() as session:
                await session.execute(
                    delete(RefreshLock).where(
                        RefreshLock.lock_name == lock_name,
                        RefreshLock.owner_token == owner_token,
                    )
                )
                await session.commit()
        except SQLAlchemyError as database_error:
            logger.error("Refresh lock release failed for %s", lock_name)
            raise DataStoreError() from database_error

    async def aclose(self) -> None:
        """Dispose the engine when owned by this lock manager."""
        if self._owns_engine:
            await self._engine.dispose()
