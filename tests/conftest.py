"""Shared pytest fixtures for the weather API test suite."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import SecretStr

from app.config import Settings


@pytest.fixture
def settings_factory() -> Callable[..., Settings]:
    """Build isolated Settings instances without reading a real .env file."""

    def build_settings(**overrides: object) -> Settings:
        base_values: dict[str, object] = {
            "aemet_api_key": SecretStr("test-api-key"),
            "refresh_enabled": False,
            "log_sink_type": "none",
            "database_url": "sqlite+aiosqlite:///:memory:",
        }
        base_values.update(overrides)
        return Settings(_env_file=None, **base_values)

    return build_settings


@pytest.fixture
def test_settings(settings_factory: Callable[..., Settings]) -> Settings:
    """Default test settings with cache/refresh/network side effects disabled."""
    return settings_factory()
