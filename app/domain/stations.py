"""Known Antarctic stations and friendly identifier aliases."""

from __future__ import annotations

SUPPORTED_STATIONS: dict[str, str] = {
    "89064": "Juan Carlos I",
    "89070": "Gabriel de Castilla",
    "89064R": "Estacion Radiometrica Juan Carlos I",
    "89064RA": "Estacion Radiometrica Juan Carlos I (hasta 08/03/2007)",
}

_NORMALIZED_ALIASES: dict[str, str] = {
    "juan carlos i": "89064",
    "juan carlos i (jci)": "89064",
    "jci": "89064",
    "gabriel de castilla": "89070",
    "gabriel de castilla (gdc)": "89070",
    "gdc": "89070",
}


def _normalize_name(raw_value: str) -> str:
    """Case-fold and collapse whitespace for friendly station names."""
    return " ".join(raw_value.strip().casefold().split())


def resolve_station_identifier(raw_value: str) -> str:
    """Resolve friendly station names/aliases to AEMET station IDs."""
    cleaned_value = raw_value.strip()
    alias_match = _NORMALIZED_ALIASES.get(_normalize_name(cleaned_value))
    return alias_match or cleaned_value


def is_supported_station(station_id: str) -> bool:
    """Return True for station IDs documented as supported by AEMET Antarctic API."""
    return station_id in SUPPORTED_STATIONS
