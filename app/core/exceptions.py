"""Application error hierarchy, codes and centralized error messages."""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    """Stable machine-readable error codes."""

    APP = "app_error"
    INVALID_INPUT = "invalid_input"
    INVALID_CONFIGURATION = "invalid_configuration"
    AEMET = "aemet_error"
    AEMET_TIMEOUT = "aemet_timeout"
    AEMET_RATE_LIMITED = "aemet_rate_limited"
    AEMET_UNAVAILABLE = "aemet_unavailable"
    AEMET_AUTH = "aemet_auth_error"
    AEMET_BAD_RESPONSE = "aemet_bad_response"
    STATION_NOT_FOUND = "station_not_found"
    DATA_STORE = "data_store_error"
    SERVICE_UNAVAILABLE = "service_unavailable"
    UNAUTHORIZED = "unauthorized"
    RATE_LIMITED = "rate_limited"


class ErrorMessage(StrEnum):
    """Centralized human-readable error messages (templates may use format fields)."""

    APP = "Unexpected application error"
    INVALID_INPUT = "Invalid input"
    INVALID_CONFIGURATION = "Invalid application configuration"
    AEMET = "Upstream AEMET error"
    AEMET_TIMEOUT = "AEMET request timed out"
    AEMET_RATE_LIMITED = "AEMET rate limit exceeded"
    AEMET_UNAVAILABLE = "AEMET service unavailable"
    AEMET_BAD_RESPONSE = "AEMET returned an unexpected response"
    AEMET_BAD_PAYLOAD = "AEMET data payload must be a list of records"
    AEMET_AUTH = "AEMET rejected the API key"
    AEMET_HTTP_STATUS = "AEMET returned unexpected HTTP status {status}"
    AEMET_INVALID_JSON = "AEMET returned invalid JSON"
    AEMET_MISSING_DATA_URL = "AEMET response did not include a valid data URL"
    AEMET_UNSAFE_URL = "AEMET returned a data URL outside aemet.es"
    STATION_NOT_FOUND = "Station data not found"
    UNKNOWN_STATION = "Unknown station: {station}"
    DATA_STORE = "Data store operation failed"
    SERVICE_UNAVAILABLE = "Service dependency is not initialized"
    REFRESH_LOCK_UNAVAILABLE = "Refresh lock backend unavailable"
    API_KEY_INVALID = "Invalid or missing API key"
    ADMIN_API_KEY_INVALID = "Invalid or missing admin API key"
    RATE_LIMITED = "Rate limit exceeded; retry later"
    API_KEY_REQUIRED = "API_KEY is required when API_AUTH_ENABLED=true"
    ADMIN_API_KEY_REQUIRED = "ADMIN_API_KEY is required when API_AUTH_ENABLED=true"

    # Configuration validation
    EMPTY_API_KEY = "AEMET_API_KEY cannot be empty"
    REFRESH_STATIONS_REQUIRED = "REFRESH_STATIONS must contain at least one station"
    REFRESH_STATIONS_ALPHANUMERIC = "REFRESH_STATIONS only allows alphanumeric identifiers"
    LOG_SINK_URL_HTTPS = "LOG_SINK_URL must use https"
    LOG_SINK_URL_REQUIRED = "LOG_SINK_URL is required when a log sink type is enabled"
    LOG_SINK_TOKEN_REQUIRED = "LOG_SINK_TOKEN is required for Splunk HEC"
    UNSUPPORTED_LOG_SINK = "Unsupported log sink type"
    DATABASE_URL_REQUIRED = "DATABASE_URL is required when CACHE_BACKEND=sql"
    DATABASE_URL_INVALID = (
        "DATABASE_URL must use postgresql+asyncpg:// or sqlite+aiosqlite://"
    )
    STORED_CACHE_PAYLOAD_INVALID = "Stored cache payload is malformed"
    QUERY_RANGE_TOO_LARGE = (
        "Date range exceeds the maximum allowed of {max_days} days"
    )

    # Input validation
    ISO_STRING_REQUIRED = "Datetime must be an ISO 8601 string"
    ISO_FORMAT = "Datetime must match YYYY-MM-DDTHH:MM:SS with optional offset"
    ISO_INVALID = "Invalid ISO 8601 datetime"
    DATETIME_AWARE = "Datetime must be timezone-aware"
    LOCAL_TIME_NONEXISTENT = "Local time does not exist in Europe/Madrid due to DST"
    EXPECTED_ISO = "Expected an ISO 8601 datetime string"
    STATIONS_STRINGS = "Station identifiers must be strings"
    INVALID_STATION_ID = "Invalid station identifier: {station!r}"
    STATION_REQUIRED = "At least one station is required"
    MAX_STATIONS = "A maximum of {max_stations} stations is allowed"
    FIELDS_STRINGS = "Field names must be strings"
    INVALID_FIELD = "Invalid weather field: {field!r}"
    END_BEFORE_START = "end must be greater than or equal to start"
    AGGREGATION_NO_INTERVALS = "Aggregation does not define intervals"
    UNSUPPORTED_AGGREGATION = "Unsupported aggregation mode"


class AppError(Exception):
    """Base class for expected application errors."""

    code: ErrorCode = ErrorCode.APP
    default_message: ErrorMessage = ErrorMessage.APP
    status_code: int = 500

    def __init__(self, message: ErrorMessage | str | None = None) -> None:
        self.message = str(message) if message is not None else str(self.default_message)
        super().__init__(self.message)


class InvalidInputError(AppError, ValueError):
    """Client supplied invalid input (also a ValueError for Pydantic validators)."""

    code = ErrorCode.INVALID_INPUT
    default_message = ErrorMessage.INVALID_INPUT
    status_code = 422


class ConfigurationError(AppError, ValueError):
    """Environment configuration is invalid."""

    code = ErrorCode.INVALID_CONFIGURATION
    default_message = ErrorMessage.INVALID_CONFIGURATION
    status_code = 500


class AemetError(AppError):
    """Base class for errors talking to the upstream AEMET API."""

    code = ErrorCode.AEMET
    default_message = ErrorMessage.AEMET
    status_code = 502


class AemetTimeoutError(AemetError):
    """AEMET did not answer within the configured timeout."""

    code = ErrorCode.AEMET_TIMEOUT
    default_message = ErrorMessage.AEMET_TIMEOUT
    status_code = 504


class AemetRateLimitError(AemetError):
    """AEMET rejected the request due to rate limiting or quota."""

    code = ErrorCode.AEMET_RATE_LIMITED
    default_message = ErrorMessage.AEMET_RATE_LIMITED
    status_code = 503


class AemetUnavailableError(AemetError):
    """AEMET is unreachable or returned a server-side error."""

    code = ErrorCode.AEMET_UNAVAILABLE
    default_message = ErrorMessage.AEMET_UNAVAILABLE
    status_code = 503


class AemetAuthError(AemetError):
    """AEMET rejected the configured API key."""

    code = ErrorCode.AEMET_AUTH
    default_message = ErrorMessage.AEMET_AUTH
    status_code = 502


class AemetResponseError(AemetError):
    """AEMET returned an unexpected or malformed payload."""

    code = ErrorCode.AEMET_BAD_RESPONSE
    default_message = ErrorMessage.AEMET_BAD_RESPONSE
    status_code = 502


class StationNotFoundError(AppError):
    """The requested station has no data available for the period."""

    code = ErrorCode.STATION_NOT_FOUND
    default_message = ErrorMessage.STATION_NOT_FOUND
    status_code = 404


class DataStoreError(AppError):
    """The fast-access data store could not be read or written."""

    code = ErrorCode.DATA_STORE
    default_message = ErrorMessage.DATA_STORE
    status_code = 500


class ServiceUnavailableError(AppError):
    """A required service dependency was not initialized."""

    code = ErrorCode.SERVICE_UNAVAILABLE
    default_message = ErrorMessage.SERVICE_UNAVAILABLE
    status_code = 503


class AuthenticationError(AppError):
    """Client did not provide a valid API key."""

    code = ErrorCode.UNAUTHORIZED
    default_message = ErrorMessage.API_KEY_INVALID
    status_code = 401


class RateLimitExceededError(AppError):
    """Client exceeded the allowed request rate."""

    code = ErrorCode.RATE_LIMITED
    default_message = ErrorMessage.RATE_LIMITED
    status_code = 429
