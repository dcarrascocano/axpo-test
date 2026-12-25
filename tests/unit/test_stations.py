"""Tests for supported station catalog and identifier aliases."""

from __future__ import annotations

import pytest

from app.domain.stations import is_supported_station, resolve_station_identifier


@pytest.mark.parametrize(
    ("raw_value", "expected_id"),
    [
        ("89064", "89064"),
        ("89070", "89070"),
        ("89064R", "89064R"),
        ("Juan Carlos I", "89064"),
        ("  juan   carlos i  ", "89064"),
        ("JCI", "89064"),
        ("Gabriel de Castilla", "89070"),
        ("gdc", "89070"),
        ("999999", "999999"),
    ],
)
def test_resolve_station_identifier(raw_value: str, expected_id: str) -> None:
    assert resolve_station_identifier(raw_value) == expected_id


def test_supported_station_catalog() -> None:
    assert is_supported_station("89064") is True
    assert is_supported_station("89070") is True
    assert is_supported_station("89064R") is True
    assert is_supported_station("89064RA") is True
    assert is_supported_station("999999") is False
