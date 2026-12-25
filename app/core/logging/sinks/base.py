"""Abstract base for HTTP JSON log sinks and sink type identifiers."""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from collections.abc import Sequence
from enum import StrEnum

import httpx

from app.core.logging.formatters import RedactingFormatter


class LogSinkType(StrEnum):
    """Supported external log collection integrations."""

    NONE = "none"
    GENERIC = "generic"
    SPLUNK_HEC = "splunk_hec"
    ELASTICSEARCH = "elasticsearch"


class BaseHttpLogSinkHandler(logging.Handler, ABC):
    """Common HTTP JSON behavior; subclasses define the payload envelope."""

    authorization_prefix: str | None = None

    def __init__(
        self,
        sink_url: str,
        sink_token: str | None,
        timeout: float,
        secrets: Sequence[str],
    ) -> None:
        super().__init__()
        headers = {"Content-Type": "application/json"}
        if sink_token and self.authorization_prefix:
            headers["Authorization"] = f"{self.authorization_prefix} {sink_token}"
        self._sink_url = sink_url
        self._client = httpx.Client(timeout=timeout, headers=headers)
        self.setFormatter(RedactingFormatter(fmt="%(message)s", secrets=secrets))

    def _event(self, record: logging.LogRecord) -> dict[str, object]:
        """Build the redacted common event body."""
        return {
            "timestamp": record.created,
            "level": record.levelname,
            "logger": record.name,
            "message": self.format(record),
        }

    @abstractmethod
    def _build_payload(self, record: logging.LogRecord) -> dict[str, object]:
        """Build the JSON payload expected by the external system."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            body = json.dumps(self._build_payload(record))
            self._client.post(self._sink_url, content=body)
        except Exception:  # noqa: BLE001 - logging must never break the app
            return

    def close(self) -> None:
        try:
            self._client.close()
        finally:
            super().close()
