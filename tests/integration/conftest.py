"""Fixtures for real AEMET integration tests (network + API key required)."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings
from app.main import create_app
from app.models.weather_block import Base


async def _create_schema(database_url: str) -> None:
    """Create ORM tables for the temporary integration SQLite database."""
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
    finally:
        await engine.dispose()


def _integration_tests_enabled() -> bool:
    """Require explicit opt-in to avoid accidental network calls in CI/local."""
    return os.environ.get("RUN_INTEGRATION_TESTS", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }


@pytest.fixture(scope="session")
def integration_settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    """Load real settings from env/.env, using a temporary SQLite backup DB."""
    if not _integration_tests_enabled():
        pytest.skip("Set RUN_INTEGRATION_TESTS=1 to run real AEMET integration tests")
    database_path = tmp_path_factory.mktemp("integration") / "weather.db"
    database_url = f"sqlite+aiosqlite:///{database_path}"
    asyncio.run(_create_schema(database_url))
    try:
        return Settings(
            refresh_enabled=False,
            log_level="WARNING",
            database_url=database_url,
        )
    except ValidationError as validation_error:
        pytest.skip(f"AEMET_API_KEY not configured for integration tests: {validation_error}")


@pytest.fixture
def integration_client(integration_settings: Settings) -> Iterator[TestClient]:
    """Yield a real TestClient app wired to AEMET and temporary SQL backup."""
    application = create_app(integration_settings)
    with TestClient(application) as client:
        yield client
