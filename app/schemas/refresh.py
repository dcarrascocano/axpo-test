"""Pydantic response models for manual refresh endpoint."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class RefreshResponse(BaseModel):
    """Summary of a manual refresh cycle."""

    status: Literal["completed", "skipped"]
    refreshed_blocks: int
    failed_blocks: int
    lookback_days: int
    stations: tuple[str, ...]
