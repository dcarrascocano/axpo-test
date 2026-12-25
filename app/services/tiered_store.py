"""Two-tier DataStore: fast memory cache backed by persistent SQL storage."""

from __future__ import annotations

from datetime import date

from app.core.exceptions import DataStoreError
from app.core.logging import get_logger
from app.services.cache import CacheEntry, DataStore

logger = get_logger(__name__)


class TieredDataStore(DataStore):
    """Read memory first, fall back to SQL backup and write through to both."""

    def __init__(self, memory_store: DataStore, backup_store: DataStore) -> None:
        self._memory_store = memory_store
        self._backup_store = backup_store

    async def get(self, station_id: str, local_day: date) -> CacheEntry | None:
        """Return from memory; on miss restore from SQL backup into memory."""
        cached_entry = await self._memory_store.get(station_id, local_day)
        if cached_entry is not None:
            return cached_entry
        try:
            backed_up_entry = await self._backup_store.get(station_id, local_day)
        except DataStoreError as backup_error:
            logger.warning(
                "Backup cache read failed station=%s day=%s: %s",
                station_id,
                local_day,
                backup_error,
            )
            return None
        if backed_up_entry is not None:
            await self._memory_store.set(station_id, local_day, backed_up_entry)
            logger.debug(
                "Restored block from SQL backup station=%s day=%s",
                station_id,
                local_day,
            )
        return backed_up_entry

    async def set(
        self, station_id: str, local_day: date, cache_entry: CacheEntry
    ) -> None:
        """Store in memory and persist to the SQL backup (best effort)."""
        await self._memory_store.set(station_id, local_day, cache_entry)
        try:
            await self._backup_store.set(station_id, local_day, cache_entry)
        except DataStoreError as backup_error:
            logger.warning(
                "Backup cache write failed station=%s day=%s: %s",
                station_id,
                local_day,
                backup_error,
            )

    async def clear(self) -> None:
        """Clear memory and SQL backup, tolerating backup failures."""
        await self._memory_store.clear()
        try:
            await self._backup_store.clear()
        except DataStoreError as backup_error:
            logger.warning("Backup cache clear failed: %s", backup_error)

    async def aclose(self) -> None:
        """Release resources from both stores."""
        await self._memory_store.aclose()
        await self._backup_store.aclose()
