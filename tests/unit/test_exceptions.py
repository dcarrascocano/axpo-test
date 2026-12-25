"""Tests for the centralized exception hierarchy and error codes."""

from __future__ import annotations

import pytest

from app.core.exceptions import (
    AemetAuthError,
    AemetError,
    AemetRateLimitError,
    AemetResponseError,
    AemetTimeoutError,
    AemetUnavailableError,
    AppError,
    AuthenticationError,
    ConfigurationError,
    DataStoreError,
    ErrorCode,
    ErrorMessage,
    InvalidInputError,
    RateLimitExceededError,
    ServiceUnavailableError,
    StationNotFoundError,
)


@pytest.mark.parametrize(
    ("error_class", "expected_status", "expected_code", "expected_message"),
    [
        (AppError, 500, ErrorCode.APP, ErrorMessage.APP),
        (InvalidInputError, 422, ErrorCode.INVALID_INPUT, ErrorMessage.INVALID_INPUT),
        (
            ConfigurationError,
            500,
            ErrorCode.INVALID_CONFIGURATION,
            ErrorMessage.INVALID_CONFIGURATION,
        ),
        (AemetError, 502, ErrorCode.AEMET, ErrorMessage.AEMET),
        (AemetTimeoutError, 504, ErrorCode.AEMET_TIMEOUT, ErrorMessage.AEMET_TIMEOUT),
        (
            AemetRateLimitError,
            503,
            ErrorCode.AEMET_RATE_LIMITED,
            ErrorMessage.AEMET_RATE_LIMITED,
        ),
        (
            AemetUnavailableError,
            503,
            ErrorCode.AEMET_UNAVAILABLE,
            ErrorMessage.AEMET_UNAVAILABLE,
        ),
        (AemetAuthError, 502, ErrorCode.AEMET_AUTH, ErrorMessage.AEMET_AUTH),
        (
            AemetResponseError,
            502,
            ErrorCode.AEMET_BAD_RESPONSE,
            ErrorMessage.AEMET_BAD_RESPONSE,
        ),
        (
            StationNotFoundError,
            404,
            ErrorCode.STATION_NOT_FOUND,
            ErrorMessage.STATION_NOT_FOUND,
        ),
        (DataStoreError, 500, ErrorCode.DATA_STORE, ErrorMessage.DATA_STORE),
        (
            ServiceUnavailableError,
            503,
            ErrorCode.SERVICE_UNAVAILABLE,
            ErrorMessage.SERVICE_UNAVAILABLE,
        ),
        (
            AuthenticationError,
            401,
            ErrorCode.UNAUTHORIZED,
            ErrorMessage.API_KEY_INVALID,
        ),
        (
            RateLimitExceededError,
            429,
            ErrorCode.RATE_LIMITED,
            ErrorMessage.RATE_LIMITED,
        ),
    ],
)
def test_exception_metadata_and_default_messages(
    error_class: type[AppError],
    expected_status: int,
    expected_code: ErrorCode,
    expected_message: ErrorMessage,
) -> None:
    error = error_class()
    assert error.status_code == expected_status
    assert error.code == expected_code
    assert error.message == str(expected_message)
    assert str(error) == error.message


def test_custom_message_overrides_default() -> None:
    error = AemetResponseError(ErrorMessage.AEMET_BAD_PAYLOAD)
    assert error.message == str(ErrorMessage.AEMET_BAD_PAYLOAD)


@pytest.mark.parametrize(
    "error_class",
    [AemetTimeoutError, AemetRateLimitError, AemetUnavailableError, AemetAuthError, AemetResponseError],
)
def test_aemet_errors_inherit_from_aemet_error(error_class: type[AemetError]) -> None:
    assert issubclass(error_class, AemetError)
    assert issubclass(error_class, AppError)


def test_validation_and_configuration_errors_are_value_errors() -> None:
    assert isinstance(InvalidInputError(), ValueError)
    assert isinstance(ConfigurationError(), ValueError)
