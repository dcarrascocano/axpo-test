"""Tests for environment settings validation and normalization."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import SecretStr, ValidationError

from app.config import DEFAULT_DATABASE_URL, LogLevel, LogSinkType, Settings


def test_default_settings_and_api_key_is_secret(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory()

    assert settings.log_level == LogLevel.INFO
    assert settings.log_sink_type == LogSinkType.NONE
    assert settings.log_sink_url is None
    assert settings.refresh_station_ids == ("89064", "89070")
    assert settings.cache_batch_max_days == 30
    assert settings.cache_immutable_after_days == 2
    assert settings.max_query_range_days == 120
    assert settings.database_url.get_secret_value() == "sqlite+aiosqlite:///:memory:"
    assert settings.refresh_min_interval_seconds == 3600
    assert settings.api_auth_enabled is False
    assert settings.api_key is None
    assert settings.admin_api_key is None
    assert settings.rate_limit_requests_per_minute == 0
    assert settings.aemet_api_key.get_secret_value() == "test-api-key"
    assert "test-api-key" not in repr(settings)
    assert "test-api-key" not in str(settings.model_dump())


def test_empty_api_key_is_rejected() -> None:
    with pytest.raises(ValidationError) as raised_error:
        Settings(_env_file=None, aemet_api_key=SecretStr("   "))
    assert "AEMET_API_KEY cannot be empty" in str(raised_error.value)


def test_refresh_stations_are_trimmed_deduplicated_and_validated(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory(refresh_stations=" 89064, 89070 ,89064 ")
    assert settings.refresh_station_ids == ("89064", "89070")

    with pytest.raises(ValidationError):
        settings_factory(refresh_stations=" , ")
    with pytest.raises(ValidationError):
        settings_factory(refresh_stations="89064,bad-id")


def test_log_level_and_sink_type_accept_lowercase(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory(log_level="debug", log_sink_type="NONE")
    assert settings.log_level == LogLevel.DEBUG
    assert settings.log_sink_type == LogSinkType.NONE


def test_empty_sink_url_and_token_are_treated_as_unset(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory(log_sink_url="", log_sink_token=" ")
    assert settings.log_sink_url is None
    assert settings.log_sink_token is None


def test_log_sink_requires_https_url_and_type_settings(
    settings_factory: Callable[..., Settings],
) -> None:
    with pytest.raises(ValidationError) as raised_error:
        settings_factory(
            log_sink_type="generic",
            log_sink_url="http://logs.example.com/ingest",
        )
    assert "LOG_SINK_URL must use https" in str(raised_error.value)

    with pytest.raises(ValidationError) as missing_url_error:
        settings_factory(log_sink_type="generic", log_sink_url="")
    assert "LOG_SINK_URL is required" in str(missing_url_error.value)

    with pytest.raises(ValidationError) as missing_token_error:
        settings_factory(
            log_sink_type="splunk_hec",
            log_sink_url="https://splunk.example.com:8088/services/collector/event",
        )
    assert "LOG_SINK_TOKEN is required for Splunk HEC" in str(missing_token_error.value)


def test_splunk_and_elasticsearch_sinks_accept_secure_configuration(
    settings_factory: Callable[..., Settings],
) -> None:
    splunk_settings = settings_factory(
        log_sink_type="splunk_hec",
        log_sink_url="https://splunk.example.com:8088/services/collector/event",
        log_sink_token="splunk-token",
    )
    elastic_settings = settings_factory(
        log_sink_type="elasticsearch",
        log_sink_url="https://elastic.example.com:9200/logs/_doc",
        log_sink_token="elastic-api-key",
    )

    assert splunk_settings.log_sink_token is not None
    assert splunk_settings.log_sink_token.get_secret_value() == "splunk-token"
    assert elastic_settings.log_sink_type == LogSinkType.ELASTICSEARCH


def test_numeric_limits_are_enforced(
    settings_factory: Callable[..., Settings],
) -> None:
    with pytest.raises(ValidationError):
        settings_factory(cache_ttl_seconds=-1)
    with pytest.raises(ValidationError):
        settings_factory(cache_max_entries=10)
    with pytest.raises(ValidationError):
        settings_factory(http_timeout_seconds=0)
    with pytest.raises(ValidationError):
        settings_factory(http_max_retries=99)
    with pytest.raises(ValidationError):
        settings_factory(refresh_hour_local=24)
    with pytest.raises(ValidationError):
        settings_factory(refresh_lookback_days=0)
    with pytest.raises(ValidationError):
        settings_factory(refresh_lock_ttl_seconds=10)
    with pytest.raises(ValidationError):
        settings_factory(cache_batch_max_days=0)
    with pytest.raises(ValidationError):
        settings_factory(cache_immutable_after_days=-1)
    with pytest.raises(ValidationError):
        settings_factory(max_query_range_days=0)
    with pytest.raises(ValidationError):
        settings_factory(refresh_min_interval_seconds=-1)
    with pytest.raises(ValidationError):
        settings_factory(rate_limit_requests_per_minute=-1)


def test_api_auth_enabled_requires_both_keys(
    settings_factory: Callable[..., Settings],
) -> None:
    with pytest.raises(ValidationError) as missing_api_key_error:
        settings_factory(api_auth_enabled=True)
    assert "API_KEY is required" in str(missing_api_key_error.value)

    with pytest.raises(ValidationError) as missing_admin_key_error:
        settings_factory(
            api_auth_enabled=True,
            api_key="public-key",
        )
    assert "ADMIN_API_KEY is required" in str(missing_admin_key_error.value)


def test_api_auth_enabled_accepts_secret_keys_without_leaking_them(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory(
        api_auth_enabled=True,
        api_key="public-key-secret",
        admin_api_key="admin-key-secret",
    )
    assert settings.api_auth_enabled is True
    assert "public-key-secret" not in repr(settings)
    assert "admin-key-secret" not in repr(settings)
    assert str(settings.api_key) == "**********"  # type: ignore[union-attr]
    assert str(settings.admin_api_key) == "**********"  # type: ignore[union-attr]


def test_default_database_url_and_empty_override(
    settings_factory: Callable[..., Settings],
) -> None:
    default_settings = Settings(_env_file=None, aemet_api_key=SecretStr("test-key"))
    empty_override_settings = settings_factory(database_url="")

    assert default_settings.database_url.get_secret_value() == DEFAULT_DATABASE_URL
    assert (
        empty_override_settings.database_url.get_secret_value()
        == DEFAULT_DATABASE_URL
    )


@pytest.mark.parametrize(
    "invalid_database_url",
    [
        "sqlite:///./axpo.db",
        "postgresql://user:pass@localhost:5432/axpo",
        "mysql+aiomysql://user:pass@localhost/axpo",
        "not-a-url",
    ],
)
def test_database_url_rejects_non_async_or_unsupported_schemes(
    settings_factory: Callable[..., Settings],
    invalid_database_url: str,
) -> None:
    with pytest.raises(ValidationError) as raised_error:
        settings_factory(database_url=invalid_database_url)
    assert (
        "DATABASE_URL must use postgresql+asyncpg:// or sqlite+aiosqlite://"
        in str(raised_error.value)
    )


def test_database_url_accepts_async_urls_without_leaking_secret(
    settings_factory: Callable[..., Settings],
) -> None:
    postgres_settings = settings_factory(
        database_url="postgresql+asyncpg://user:super-secret@localhost:5432/axpo",
    )
    sqlite_settings = settings_factory(
        database_url="sqlite+aiosqlite:///:memory:",
    )

    assert (
        postgres_settings.database_url.get_secret_value()
        == "postgresql+asyncpg://user:super-secret@localhost:5432/axpo"
    )
    assert "super-secret" not in repr(postgres_settings)
    assert (
        sqlite_settings.database_url.get_secret_value()
        == "sqlite+aiosqlite:///:memory:"
    )
