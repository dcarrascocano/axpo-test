"""Tests for secure logging redaction and external log sinks."""

from __future__ import annotations

import json
import logging

import httpx
import pytest
import respx

from app.core.exceptions import ErrorCode, InvalidInputError
from app.core.logging import configure_logging, shutdown_logging
from app.core.logging.formatters import RedactingFormatter
from app.core.logging.sinks import (
    ElasticsearchLogSinkHandler,
    GenericLogSinkHandler,
    LogSinkType,
    SplunkHecLogSinkHandler,
    build_sink_handler,
)


def _build_record(message: str) -> logging.LogRecord:
    return logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
    )


def test_redacting_formatter_masks_patterns_and_known_secrets() -> None:
    formatter = RedactingFormatter(fmt="%(message)s", secrets=("super-secret-key",))
    formatted = formatter.format(
        _build_record(
            "value=super-secret-key api_key=abc123 token: xyz "
            "Authorization: Bearer jwt-token password=p4ss"
        )
    )

    assert "super-secret-key" not in formatted
    assert "abc123" not in formatted
    assert "xyz" not in formatted
    assert "jwt-token" not in formatted
    assert "p4ss" not in formatted
    assert "[REDACTED]" in formatted


def test_redacting_formatter_keeps_normal_messages() -> None:
    formatter = RedactingFormatter(fmt="%(message)s")
    assert formatter.format(_build_record("Fetched block station=89064")) == (
        "Fetched block station=89064"
    )


def test_redacting_formatter_masks_presigned_url_parameters() -> None:
    formatter = RedactingFormatter(fmt="%(message)s")
    formatted = formatter.format(
        _build_record(
            "GET https://cdn.example/file?Expires=123&Signature=abc123&Key-Pair-Id=SECRET"
        )
    )

    assert "abc123" not in formatted
    assert "SECRET" not in formatted
    assert "Signature=[REDACTED]" in formatted
    assert "Key-Pair-Id=[REDACTED]" in formatted


def test_configure_logging_suppresses_noisy_http_clients() -> None:
    configure_logging(level="DEBUG")
    try:
        assert logging.getLogger("httpx").level == logging.WARNING
        assert logging.getLogger("httpcore").level == logging.WARNING
    finally:
        shutdown_logging()


def test_application_logging_redacts_api_and_admin_keys(
    settings_factory,
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_configure_logging(**kwargs: object) -> None:
        captured.update(kwargs)

    monkeypatch.setattr("app.main.configure_logging", fake_configure_logging)
    from app.main import _configure_application_logging

    settings = settings_factory(
        api_auth_enabled=True,
        api_key="public-api-secret",
        admin_api_key="admin-api-secret",
        log_sink_token="sink-token-secret",
    )
    _configure_application_logging(settings)

    redacted_secrets = captured["secrets"]
    assert isinstance(redacted_secrets, tuple)
    assert "public-api-secret" in redacted_secrets
    assert "admin-api-secret" in redacted_secrets
    assert "test-api-key" in redacted_secrets
    assert captured["sink_token"] == "sink-token-secret"


def test_build_sink_handler_returns_configured_handlers() -> None:
    generic_handler = build_sink_handler(
        LogSinkType.GENERIC,
        "https://logs.example.com/ingest",
        None,
        1.0,
        (),
    )
    splunk_handler = build_sink_handler(
        "splunk_hec",
        "https://splunk.example.com/services/collector/event",
        "splunk-token",
        1.0,
        (),
    )
    elasticsearch_handler = build_sink_handler(
        "elasticsearch",
        "https://elastic.example.com/logs/_doc",
        "es-token",
        1.0,
        (),
    )

    assert isinstance(generic_handler, GenericLogSinkHandler)
    assert isinstance(splunk_handler, SplunkHecLogSinkHandler)
    assert isinstance(elasticsearch_handler, ElasticsearchLogSinkHandler)
    generic_handler.close()
    splunk_handler.close()
    elasticsearch_handler.close()


def test_build_sink_handler_rejects_unknown_type() -> None:
    with pytest.raises(InvalidInputError) as raised_error:
        build_sink_handler("unknown", "https://logs.example.com/ingest", None, 1.0, ())
    assert raised_error.value.code == ErrorCode.INVALID_INPUT


@respx.mock
def test_generic_sink_sends_redacted_json_with_bearer_token() -> None:
    route = respx.post("https://logs.example.com/ingest").mock(
        return_value=httpx.Response(200)
    )
    handler = GenericLogSinkHandler(
        "https://logs.example.com/ingest",
        "bearer-token",
        timeout=1.0,
        secrets=("known-secret",),
    )
    try:
        handler.handle(_build_record("msg known-secret api_key=leak"))
    finally:
        handler.close()

    request = route.calls[0].request
    assert request.headers["Authorization"] == "Bearer bearer-token"
    payload = json.loads(request.content)
    assert payload["level"] == "INFO"
    assert payload["logger"] == "app.test"
    assert "known-secret" not in payload["message"]
    assert "leak" not in payload["message"]


@respx.mock
def test_splunk_hec_sink_builds_event_envelope() -> None:
    route = respx.post(
        "https://splunk.example.com:8088/services/collector/event"
    ).mock(return_value=httpx.Response(200))
    handler = SplunkHecLogSinkHandler(
        "https://splunk.example.com:8088/services/collector/event",
        "splunk-token",
        timeout=1.0,
        secrets=(),
    )
    try:
        handler.emit(_build_record("hello splunk"))
    finally:
        handler.close()

    request = route.calls[0].request
    assert request.headers["Authorization"] == "Splunk splunk-token"
    payload = json.loads(request.content)
    assert set(payload) == {"time", "source", "sourcetype", "event"}
    assert payload["source"] == "axpo-weather-api"
    assert payload["sourcetype"] == "_json"
    assert payload["event"]["message"] == "hello splunk"


@respx.mock
def test_elasticsearch_sink_builds_document_with_timestamp() -> None:
    route = respx.post("https://elastic.example.com/logs/_doc").mock(
        return_value=httpx.Response(201)
    )
    handler = ElasticsearchLogSinkHandler(
        "https://elastic.example.com/logs/_doc",
        "es-api-key",
        timeout=1.0,
        secrets=(),
    )
    try:
        handler.emit(_build_record("hello elastic"))
    finally:
        handler.close()

    request = route.calls[0].request
    assert request.headers["Authorization"] == "ApiKey es-api-key"
    payload = json.loads(request.content)
    assert payload["message"] == "hello elastic"
    assert payload["service.name"] == "axpo-weather-api"
    assert payload["@timestamp"].endswith("+00:00")


@respx.mock
def test_sink_failure_never_raises_from_emit() -> None:
    respx.post("https://logs.example.com/ingest").mock(
        return_value=httpx.Response(500)
    )
    handler = GenericLogSinkHandler(
        "https://logs.example.com/ingest",
        None,
        timeout=1.0,
        secrets=(),
    )
    try:
        handler.emit(_build_record("message with failing collector"))
    finally:
        handler.close()


@respx.mock
def test_configure_logging_ships_redacted_records_through_queue() -> None:
    route = respx.post("https://logs.example.com/ingest").mock(
        return_value=httpx.Response(200)
    )
    configure_logging(
        level="INFO",
        secrets=("api-secret-value",),
        sink_type="generic",
        sink_url="https://logs.example.com/ingest",
        sink_token="sink-token-value",
        sink_timeout=1.0,
    )
    try:
        logging.getLogger("app.test.queue").info(
            "event api-secret-value api_key=query-secret"
        )
    finally:
        shutdown_logging()

    assert route.call_count == 1
    request = route.calls[0].request
    assert request.headers["Authorization"] == "Bearer sink-token-value"
    payload = json.loads(request.content)
    assert "api-secret-value" not in payload["message"]
    assert "query-secret" not in payload["message"]
    assert "sink-token-value" not in payload["message"]
