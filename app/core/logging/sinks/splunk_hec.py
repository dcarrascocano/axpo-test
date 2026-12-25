"""Splunk HTTP Event Collector (HEC) log sink."""

from __future__ import annotations

import logging
from typing import override

from app.core.logging.sinks.base import BaseHttpLogSinkHandler


class SplunkHecLogSinkHandler(BaseHttpLogSinkHandler):
    """Splunk HEC sink using the official event envelope."""

    authorization_prefix = "Splunk"

    @override
    def _build_payload(self, record: logging.LogRecord) -> dict[str, object]:
        return {
            "time": record.created,
            "source": "axpo-weather-api",
            "sourcetype": "_json",
            "event": self._event(record),
        }
