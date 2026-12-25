"""Application configuration loaded from environment variables."""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.exceptions import ConfigurationError, ErrorMessage
from app.core.logging.sinks.base import LogSinkType


class LogLevel(StrEnum):
    """Supported logging levels."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


DEFAULT_DATABASE_URL = "sqlite+aiosqlite:///./axpo_local.db"
_ALLOWED_DATABASE_SCHEMES = ("postgresql+asyncpg", "sqlite+aiosqlite")


class Settings(BaseSettings):
    """Service operational settings (the API key is never logged)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    aemet_api_key: SecretStr = Field(..., description="Personal AEMET OpenData API key")
    aemet_base_url: AnyHttpUrl = Field(
        default=AnyHttpUrl("https://opendata.aemet.es/opendata"),
        description="Base URL of the AEMET API",
    )
    cache_ttl_seconds: int = Field(default=1800, ge=0, le=86_400)
    cache_max_entries: int = Field(default=5000, ge=100, le=100_000)
    cache_batch_max_days: int = Field(default=30, ge=1, le=90)
    cache_immutable_after_days: int = Field(default=2, ge=0, le=30)
    max_query_range_days: int = Field(default=120, ge=1, le=3660)
    api_auth_enabled: bool = False
    api_key: SecretStr | None = None
    admin_api_key: SecretStr | None = None
    rate_limit_requests_per_minute: int = Field(default=0, ge=0, le=10_000)
    database_url: SecretStr = Field(
        default=SecretStr(DEFAULT_DATABASE_URL),
        description="Async SQLAlchemy URL for the persistent cache backup",
    )
    http_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    http_max_retries: int = Field(default=2, ge=0, le=5)
    log_level: LogLevel = LogLevel.INFO
    log_sink_type: LogSinkType = LogSinkType.NONE
    log_sink_url: AnyHttpUrl | None = None
    log_sink_token: SecretStr | None = None
    log_sink_timeout_seconds: float = Field(default=2.0, gt=0, le=10)

    # Daily automatic refresh from AEMET.
    refresh_enabled: bool = True
    refresh_hour_local: int = Field(default=6, ge=0, le=23)
    refresh_lookback_days: int = Field(default=3, ge=1, le=31)
    refresh_lock_ttl_seconds: int = Field(default=900, ge=30, le=86_400)
    refresh_min_interval_seconds: int = Field(default=3600, ge=0, le=86_400)
    refresh_stations: str = "89064,89070"

    @field_validator("refresh_stations")
    @classmethod
    def normalize_refresh_stations(cls, stations_config_value: str) -> str:
        """Normalize the comma-separated station list and reject empty values."""
        station_identifiers = [
            station_identifier.strip()
            for station_identifier in stations_config_value.split(",")
            if station_identifier.strip()
        ]
        if not station_identifiers:
            raise ConfigurationError(ErrorMessage.REFRESH_STATIONS_REQUIRED)
        if not all(identifier.isalnum() for identifier in station_identifiers):
            raise ConfigurationError(ErrorMessage.REFRESH_STATIONS_ALPHANUMERIC)
        return ",".join(dict.fromkeys(station_identifiers))

    @property
    def refresh_station_ids(self) -> tuple[str, ...]:
        """Immutable tuple of station IDs to refresh."""
        return tuple(self.refresh_stations.split(","))

    @field_validator("aemet_api_key")
    @classmethod
    def reject_empty_api_key(cls, api_key_value: SecretStr) -> SecretStr:
        """Prevent starting with an empty or whitespace-only API key."""
        if not api_key_value.get_secret_value().strip():
            raise ConfigurationError(ErrorMessage.EMPTY_API_KEY)
        return api_key_value

    @field_validator("log_level", mode="before")
    @classmethod
    def normalize_log_level(cls, raw_log_level: object) -> object:
        """Accept lowercase log levels from the environment."""
        return raw_log_level.upper() if isinstance(raw_log_level, str) else raw_log_level

    @field_validator("log_sink_type", mode="before")
    @classmethod
    def normalize_log_sink_type(cls, raw_sink_type: object) -> object:
        """Accept lowercase sink types from the environment."""
        return raw_sink_type.lower() if isinstance(raw_sink_type, str) else raw_sink_type

    @field_validator(
        "log_sink_url",
        "log_sink_token",
        "api_key",
        "admin_api_key",
        mode="before",
    )
    @classmethod
    def empty_optional_settings_to_none(cls, raw_sink_setting: object) -> object:
        """Treat empty environment values as unset."""
        if isinstance(raw_sink_setting, str) and not raw_sink_setting.strip():
            return None
        return raw_sink_setting

    @field_validator("database_url", mode="before")
    @classmethod
    def default_empty_database_url(cls, raw_database_url: object) -> object:
        """Use the local SQLite backup URL when the variable is empty."""
        if raw_database_url is None or (
            isinstance(raw_database_url, str) and not raw_database_url.strip()
        ):
            return DEFAULT_DATABASE_URL
        return raw_database_url

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, database_url_value: SecretStr) -> SecretStr:
        """Require an async SQLAlchemy driver scheme for SQL storage."""
        raw_url = database_url_value.get_secret_value().strip()
        scheme = urlsplit(raw_url).scheme.lower()
        if scheme not in _ALLOWED_DATABASE_SCHEMES:
            raise ConfigurationError(ErrorMessage.DATABASE_URL_INVALID)
        return database_url_value

    @field_validator("log_sink_url")
    @classmethod
    def require_https_log_sink(
        cls, sink_url_value: AnyHttpUrl | None
    ) -> AnyHttpUrl | None:
        """Prevent sending logs (and optional token) over plaintext HTTP."""
        if sink_url_value is not None and sink_url_value.scheme != "https":
            raise ConfigurationError(ErrorMessage.LOG_SINK_URL_HTTPS)
        return sink_url_value

    @model_validator(mode="after")
    def validate_api_auth(self) -> Settings:
        """Require API and admin keys when API authentication is enabled."""
        if self.api_auth_enabled:
            if self.api_key is None:
                raise ConfigurationError(ErrorMessage.API_KEY_REQUIRED)
            if self.admin_api_key is None:
                raise ConfigurationError(ErrorMessage.ADMIN_API_KEY_REQUIRED)
        return self

    @model_validator(mode="after")
    def validate_log_sink(self) -> Settings:
        """Ensure the selected external log sink has its required settings."""
        if self.log_sink_type == LogSinkType.NONE:
            return self
        if self.log_sink_url is None:
            raise ConfigurationError(ErrorMessage.LOG_SINK_URL_REQUIRED)
        if self.log_sink_type == LogSinkType.SPLUNK_HEC and self.log_sink_token is None:
            raise ConfigurationError(ErrorMessage.LOG_SINK_TOKEN_REQUIRED)
        return self




@lru_cache
def get_settings() -> Settings:
    """Return the cached singleton configuration instance."""
    return Settings()  # type: ignore[call-arg]
