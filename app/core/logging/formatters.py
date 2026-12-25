"""Secure log formatting helpers with secret redaction."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence

LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
_REDACTED = "[REDACTED]"
_SENSITIVE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?i)\b(authorization\s*[:=]\s*bearer\s+)([^\s,'\"&]+)"),
        r"\1[REDACTED]",
    ),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|token|password|secret|authorization)"
            r"(['\"]?\s*[:=]\s*['\"]?)([^\s,'\"&]+)"
        ),
        r"\1\2[REDACTED]",
    ),
    (
        re.compile(
            r"(?i)\b(signature|key-pair-id|x-amz-signature|x-amz-credential)"
            r"\s*=\s*([^&\s,'\"]+)"
        ),
        r"\1=[REDACTED]",
    ),
)


class RedactingFormatter(logging.Formatter):
    """Formatter that masks sensitive patterns and configured secret values."""

    def __init__(
        self,
        fmt: str = LOG_FORMAT,
        secrets: Sequence[str] = (),
    ) -> None:
        super().__init__(fmt)
        self._secrets = tuple(secret for secret in secrets if secret)

    def redact(self, text: str) -> str:
        """Mask known secrets and common key/token patterns."""
        redacted_text = text
        for secret in self._secrets:
            if len(secret) >= 4:
                redacted_text = redacted_text.replace(secret, _REDACTED)
        for pattern, replacement in _SENSITIVE_PATTERNS:
            redacted_text = pattern.sub(replacement, redacted_text)
        return redacted_text

    def format(self, record: logging.LogRecord) -> str:
        return self.redact(super().format(record))
