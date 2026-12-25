"""Generic HTTPS JSON webhook log sink."""

from __future__ import annotations

import logging
from typing import override

from app.core.logging.sinks.base import BaseHttpLogSinkHandler


class GenericLogSinkHandler(BaseHttpLogSinkHandler):
    """Generic HTTPS JSON webhook sink (Bearer token optional)."""

    authorization_prefix = "Bearer"

    @override
    def _build_payload(self, record: logging.LogRecord) -> dict[str, object]:
        return self._event(record)
