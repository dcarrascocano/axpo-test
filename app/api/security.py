"""Authentication and rate-limiting FastAPI dependencies."""

from __future__ import annotations

import hashlib
import secrets
from typing import Annotated

from fastapi import Depends, Request

from app.api.dependencies import get_app_settings, get_rate_limiter
from app.config import Settings
from app.core.exceptions import (
    AuthenticationError,
    DataStoreError,
    ErrorMessage,
    RateLimitExceededError,
)
from app.core.logging import get_logger
from app.services.rate_limit import SqlRateLimiter

logger = get_logger(__name__)


def _keys_match(provided_key: str, expected_key: str) -> bool:
    """Compare API keys in constant time."""
    if not provided_key or not expected_key:
        return False
    return secrets.compare_digest(
        provided_key.encode("utf-8"),
        expected_key.encode("utf-8"),
    )


async def require_api_key(
    request: Request,
    active_settings: Annotated[Settings, Depends(get_app_settings)],
) -> None:
    """Require X-API-Key for public data endpoints when auth is enabled."""
    if not active_settings.api_auth_enabled:
        return
    provided_key = request.headers.get("x-api-key", "")
    expected_key = (
        active_settings.api_key.get_secret_value()
        if active_settings.api_key is not None
        else ""
    )
    if not _keys_match(provided_key, expected_key):
        raise AuthenticationError(ErrorMessage.API_KEY_INVALID)


async def require_admin_api_key(
    request: Request,
    active_settings: Annotated[Settings, Depends(get_app_settings)],
) -> None:
    """Require the admin key for refresh endpoint when auth is enabled."""
    if not active_settings.api_auth_enabled:
        return
    provided_key = request.headers.get("x-api-key", "")
    expected_key = (
        active_settings.admin_api_key.get_secret_value()
        if active_settings.admin_api_key is not None
        else ""
    )
    if not _keys_match(provided_key, expected_key):
        raise AuthenticationError(ErrorMessage.ADMIN_API_KEY_INVALID)


def _client_identifier(request: Request, *, api_auth_enabled: bool) -> str:
    """Use validated API key hash only when auth is enabled; otherwise client IP."""
    if api_auth_enabled:
        provided_key = request.headers.get("x-api-key")
        if provided_key:
            return hashlib.sha256(provided_key.encode("utf-8")).hexdigest()[:32]
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip
    if request.client is not None:
        return request.client.host
    return "unknown"


async def enforce_rate_limit(
    request: Request,
    active_settings: Annotated[Settings, Depends(get_app_settings)],
    rate_limiter: Annotated[SqlRateLimiter, Depends(get_rate_limiter)],
) -> None:
    """Apply per-client/path fixed-minute rate limit when configured."""
    limit = active_settings.rate_limit_requests_per_minute
    if limit <= 0:
        return
    client_identifier = _client_identifier(
        request,
        api_auth_enabled=active_settings.api_auth_enabled,
    )
    bucket_key = f"{request.method}:{request.url.path}:{client_identifier}"
    try:
        allowed = await rate_limiter.allow(bucket_key, limit)
    except DataStoreError as rate_error:
        logger.warning(
            "Rate limiter backend failed (%s); allowing request",
            rate_error,
        )
        return
    if not allowed:
        raise RateLimitExceededError()
