"""Elasticsearch document API log sink."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import override

from app.core.logging.sinks.base import BaseHttpLogSinkHandler


class ElasticsearchLogSinkHandler(BaseHttpLogSinkHandler):
    """Elasticsearch sink pointing to an index ``_doc`` endpoint."""

    authorization_prefix = "ApiKey"

    @override
    def _build_payload(self, record: logging.LogRecord) -> dict[str, object]:
        event = self._event(record)
        event["@timestamp"] = datetime.fromtimestamp(
            record.created, tz=UTC
        ).isoformat()
        event["service.name"] = "axpo-weather-api"
        return event
