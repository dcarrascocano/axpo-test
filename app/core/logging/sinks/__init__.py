"""Registry and factory for external log sinks."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Protocol

from app.core.exceptions import ErrorMessage, InvalidInputError
from app.core.logging.sinks.base import BaseHttpLogSinkHandler, LogSinkType
from app.core.logging.sinks.elasticsearch import ElasticsearchLogSinkHandler
from app.core.logging.sinks.generic import GenericLogSinkHandler
from app.core.logging.sinks.splunk_hec import SplunkHecLogSinkHandler


class LogSinkFactory(Protocol):
    """Structural contract for sink factory callables/classes."""

    def __call__(
        self,
        sink_url: str,
        sink_token: str | None,
        timeout: float,
        secrets: Sequence[str],
    ) -> logging.Handler: ...


_SINK_FACTORIES: dict[LogSinkType, LogSinkFactory] = {
    LogSinkType.GENERIC: GenericLogSinkHandler,
    LogSinkType.SPLUNK_HEC: SplunkHecLogSinkHandler,
    LogSinkType.ELASTICSEARCH: ElasticsearchLogSinkHandler,
}


def build_sink_handler(
    sink_type: str | LogSinkType,
    sink_url: str,
    sink_token: str | None,
    timeout: float,
    secrets: Sequence[str],
) -> logging.Handler:
    """Create the configured third-party sink handler via the registry."""
    try:
        normalized_type = LogSinkType(str(sink_type).lower())
    except ValueError as validation_error:
        raise InvalidInputError(ErrorMessage.UNSUPPORTED_LOG_SINK) from validation_error
    factory = _SINK_FACTORIES.get(normalized_type)
    if factory is None:
        raise InvalidInputError(ErrorMessage.UNSUPPORTED_LOG_SINK)
    return factory(sink_url, sink_token, timeout, secrets)


__all__ = [
    "BaseHttpLogSinkHandler",
    "ElasticsearchLogSinkHandler",
    "GenericLogSinkHandler",
    "LogSinkFactory",
    "LogSinkType",
    "SplunkHecLogSinkHandler",
    "build_sink_handler",
]
