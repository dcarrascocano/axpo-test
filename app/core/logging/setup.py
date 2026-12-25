"""Logging setup with console output, redaction and optional external sink."""

from __future__ import annotations

import logging
import sys
from collections.abc import Sequence
from logging.handlers import QueueHandler, QueueListener
from queue import SimpleQueue

from app.core.logging.formatters import LOG_FORMAT, RedactingFormatter
from app.core.logging.sinks import LogSinkType, build_sink_handler

_owned_handlers: list[logging.Handler] = []
_listener: QueueListener | None = None
_sink_handler: logging.Handler | None = None


def _cleanup_logging() -> None:
    """Stop the listener and remove previously owned handlers."""
    global _listener, _sink_handler
    root_logger = logging.getLogger()
    if _listener is not None:
        _listener.stop()
        _listener = None
    for handler in _owned_handlers:
        root_logger.removeHandler(handler)
        handler.close()
    _owned_handlers.clear()
    if _sink_handler is not None:
        _sink_handler.close()
        _sink_handler = None


def configure_logging(
    level: str = "INFO",
    *,
    secrets: Sequence[str] = (),
    sink_type: str | LogSinkType = LogSinkType.NONE,
    sink_url: str | None = None,
    sink_token: str | None = None,
    sink_timeout: float = 2.0,
) -> None:
    """Configure root logging, redaction and an optional external JSON sink."""
    global _listener, _sink_handler
    _cleanup_logging()
    normalized_level = str(level).upper()
    all_secrets = tuple(secrets) + ((sink_token,) if sink_token else ())

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(RedactingFormatter(LOG_FORMAT, secrets=all_secrets))
    logging.getLogger().addHandler(console_handler)
    _owned_handlers.append(console_handler)

    if sink_url and str(sink_type).lower() != LogSinkType.NONE.value:
        log_queue: SimpleQueue[logging.LogRecord] = SimpleQueue()
        queue_handler = QueueHandler(log_queue)
        _sink_handler = build_sink_handler(
            sink_type,
            sink_url,
            sink_token,
            sink_timeout,
            all_secrets,
        )
        _listener = QueueListener(
            log_queue,
            _sink_handler,
            respect_handler_level=True,
        )
        logging.getLogger().addHandler(queue_handler)
        _owned_handlers.append(queue_handler)
        _listener.start()

    root_logger = logging.getLogger()
    root_logger.setLevel(normalized_level)
    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(logger_name).setLevel(normalized_level)
    # Never let HTTP client INFO logs expose signed URLs or query parameters.
    for noisy_logger_name in ("httpx", "httpcore"):
        logging.getLogger(noisy_logger_name).setLevel(logging.WARNING)


def shutdown_logging() -> None:
    """Flush/stop background log sink; call on application shutdown."""
    _cleanup_logging()


def get_logger(logger_name: str) -> logging.Logger:
    """Return a logger under the application namespace."""
    if logger_name == "app" or logger_name.startswith("app."):
        return logging.getLogger(logger_name)
    return logging.getLogger(f"app.{logger_name}")
