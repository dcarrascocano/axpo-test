"""Async AEMET OpenData client with two-step fetch, retries and timeouts."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Self
from urllib.parse import ParseResult, urlparse

import httpx

from app.config import Settings
from app.core.exceptions import (
    AemetAuthError,
    AemetRateLimitError,
    AemetResponseError,
    AemetTimeoutError,
    AemetUnavailableError,
    AppError,
    ErrorMessage,
    InvalidInputError,
    StationNotFoundError,
)
from app.core.logging import get_logger
from app.domain.timezones import UTC, is_aware

logger = get_logger(__name__)

_ANTARCTICA_PATH = "/api/antartida/datos/fechaini/{start}/fechafin/{end}/estacion/{station}"
_ALLOWED_HOST_SUFFIX = "aemet.es"
_HTTP_STATUS_ERRORS: dict[int, type[AppError]] = {
    401: AemetAuthError,
    403: AemetAuthError,
    404: StationNotFoundError,
    429: AemetRateLimitError,
}


def format_aemet_datetime(datetime_value: datetime) -> str:
    """Format an aware datetime as AEMET path parameter (UTC suffix)."""
    if not is_aware(datetime_value):
        raise InvalidInputError(ErrorMessage.DATETIME_AWARE)
    return datetime_value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SUTC")


def _has_allowed_port(parsed_url: ParseResult) -> bool:
    """Allow default HTTPS port or no explicit port; reject malformed/other ports."""
    try:
        return parsed_url.port in (None, 443)
    except ValueError:
        return False


def _validate_data_url(raw_data_url: object) -> str:
    """Validate that the AEMET-provided data URL is HTTPS on aemet.es (SSRF guard)."""
    if not isinstance(raw_data_url, str) or not raw_data_url.strip():
        raise AemetResponseError(ErrorMessage.AEMET_MISSING_DATA_URL)
    cleaned_url = raw_data_url.strip()
    parsed_url = urlparse(cleaned_url)
    hostname = (parsed_url.hostname or "").lower()
    allowed_host = (
        hostname == _ALLOWED_HOST_SUFFIX
        or hostname.endswith(f".{_ALLOWED_HOST_SUFFIX}")
    )
    invalid_url_conditions = [
        parsed_url.scheme != "https",
        not allowed_host,
        parsed_url.username is not None,
        parsed_url.password is not None,
        not _has_allowed_port(parsed_url),
    ]
    if any(invalid_url_conditions):
        raise AemetResponseError(ErrorMessage.AEMET_UNSAFE_URL)
    return cleaned_url


def _status_code(raw_status_value: object) -> int | None:
    """Extract an integer status from AEMET envelope values."""
    if isinstance(raw_status_value, bool):
        return None
    if isinstance(raw_status_value, int):
        return raw_status_value
    if isinstance(raw_status_value, str) and raw_status_value.strip().isdigit():
        return int(raw_status_value.strip())
    return None


class AemetClient:
    """Reusable async client for the AEMET Antarctic endpoint."""

    def __init__(self, settings: Settings, http_client: httpx.AsyncClient | None = None) -> None:
        self._settings = settings
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(settings.http_timeout_seconds),
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the owned HTTP client."""
        if self._owns_client:
            await self._client.aclose()

    def _auth_headers(self) -> dict[str, str]:
        """Return auth headers without ever logging the secret key."""
        return {"api_key": self._settings.aemet_api_key.get_secret_value()}

    def _raise_for_status(self, http_status: int) -> None:
        """Translate HTTP/envelope status codes into domain exceptions."""
        if http_status == 200:
            return
        error_class = _HTTP_STATUS_ERRORS.get(http_status)
        if error_class is None and http_status >= 500:
            error_class = AemetUnavailableError
        if error_class is None:
            raise AemetResponseError(
                ErrorMessage.AEMET_HTTP_STATUS.format(status=http_status)
            )
        raise error_class()

    def _is_retryable(self, error: Exception) -> bool:
        """Only transient upstream failures are retried."""
        return isinstance(
            error,
            (AemetTimeoutError, AemetRateLimitError, AemetUnavailableError),
        )

    async def _get_json(self, request_url: str) -> object:
        """GET a JSON document with bounded exponential-backoff retries."""
        max_retries = self._settings.http_max_retries
        for attempt_number in range(max_retries + 1):
            error: Exception
            try:
                response = await self._client.get(
                    request_url, headers=self._auth_headers()
                )
            except httpx.TimeoutException as timeout_error:
                error = AemetTimeoutError()
                error.__cause__ = timeout_error
            except httpx.HTTPError as transport_error:
                error = AemetUnavailableError()
                error.__cause__ = transport_error
            else:
                try:
                    self._raise_for_status(response.status_code)
                    return response.json()
                except ValueError as parse_error:
                    error = AemetResponseError(ErrorMessage.AEMET_INVALID_JSON)
                    error.__cause__ = parse_error
                except (
                    AemetAuthError,
                    AemetRateLimitError,
                    AemetResponseError,
                    AemetUnavailableError,
                    StationNotFoundError,
                ) as upstream_error:
                    error = upstream_error

            if attempt_number >= max_retries or not self._is_retryable(error):
                raise error
            retry_delay = 0.5 * (2**attempt_number)
            logger.warning(
                "AEMET request failed (attempt %s/%s): %s; retrying in %.1fs",
                attempt_number + 1,
                max_retries + 1,
                error,
                retry_delay,
            )
            await asyncio.sleep(retry_delay)
        raise AemetUnavailableError()

    async def fetch_station_data(
        self, station_id: str, start: datetime, end: datetime
    ) -> list[object]:
        """Fetch raw AEMET records for a station in the [start, end) range."""
        if not station_id.isalnum():
            raise InvalidInputError(ErrorMessage.INVALID_STATION_ID.format(station=station_id))
        if not is_aware(start) or not is_aware(end):
            raise InvalidInputError(ErrorMessage.DATETIME_AWARE)
        end_utc, start_utc = end.astimezone(UTC), start.astimezone(UTC)
        if end_utc <= start_utc:
            return []

        inclusive_end = max(start_utc, end_utc - timedelta(seconds=1))
        endpoint_path = _ANTARCTICA_PATH.format(
            start=format_aemet_datetime(start_utc),
            end=format_aemet_datetime(inclusive_end),
            station=station_id,
        )
        base_url = str(self._settings.aemet_base_url).rstrip("/")
        response_envelope = await self._get_json(f"{base_url}{endpoint_path}")
        if not isinstance(response_envelope, dict):
            raise AemetResponseError(ErrorMessage.AEMET_BAD_PAYLOAD)
        envelope_status = _status_code(response_envelope.get("estado"))
        if envelope_status is not None:
            self._raise_for_status(envelope_status)

        data_url = _validate_data_url(response_envelope.get("datos"))
        data_payload = await self._get_json(data_url)
        if not isinstance(data_payload, list):
            raise AemetResponseError(ErrorMessage.AEMET_BAD_PAYLOAD)
        return data_payload
