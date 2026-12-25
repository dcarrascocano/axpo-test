"""Tests for mapping raw AEMET records into domain samples."""

from __future__ import annotations

import pytest

from app.core.exceptions import AemetResponseError, ErrorCode
from app.domain.mapping import map_aemet_records


def test_map_records_maps_fields_and_normalizes_timestamps_to_madrid() -> None:
    raw_records = [
        {
            "nombre": "JUAN CARLOS I",
            "fhora": "2026-10-25T00:30:00",
            "temp": "-1.4",
            "pres": "987,2",
            "vel": 6.1,
        },
        {
            "nombre": "JUAN CARLOS I",
            "fhora": "2026-10-25T01:30:00Z",
            "temp": "-1,6",
            "pres": 987,
            "vel": "5.8",
        },
    ]

    dataset = map_aemet_records(raw_records, "89064")

    assert dataset.station_id == "89064"
    assert dataset.station == "JUAN CARLOS I"
    assert len(dataset.samples) == 2
    first_sample, second_sample = dataset.samples
    assert first_sample.datetime.isoformat() == "2026-10-25T02:30:00+02:00"
    assert first_sample.temperature == -1.4
    assert first_sample.pressure == 987.2
    assert first_sample.wind_speed == 6.1
    assert second_sample.datetime.isoformat() == "2026-10-25T02:30:00+01:00"
    assert second_sample.temperature == -1.6
    assert second_sample.pressure == 987.0
    assert second_sample.wind_speed == 5.8


def test_map_records_accepts_utc_suffix_and_sorts_by_utc_instant() -> None:
    raw_records = [
        {"nombre": "BASE", "fhora": "2026-07-01T12:10:00UTC", "temp": "2"},
        {"nombre": "BASE", "fhora": "2026-07-01T12:00:00+00:00", "temp": "1"},
    ]

    dataset = map_aemet_records(raw_records, "89070")

    assert [sample.temperature for sample in dataset.samples] == [1.0, 2.0]
    assert dataset.samples[0].datetime.isoformat() == "2026-07-01T14:00:00+02:00"


def test_map_records_turns_missing_or_invalid_values_into_none() -> None:
    raw_records = [
        {
            "nombre": "BASE",
            "fhora": "2026-07-01T12:00:00Z",
            "temp": "",
            "pres": "not-a-number",
            "vel": True,
        },
        {
            "nombre": "BASE",
            "fhora": "2026-07-01T12:10:00Z",
            "temp": "nan",
            "pres": "inf",
            "vel": None,
        },
    ]

    dataset = map_aemet_records(raw_records, "89070")

    assert len(dataset.samples) == 2
    assert all(
        sample.temperature is None
        and sample.pressure is None
        and sample.wind_speed is None
        for sample in dataset.samples
    )


def test_map_records_skips_malformed_records_and_missing_timestamps() -> None:
    raw_records = [
        "not-an-object",
        {"nombre": "BASE", "temp": "1"},
        {"nombre": "BASE", "fhora": "invalid-date", "temp": "2"},
        {"nombre": "BASE", "fhora": "2026-07-01T12:00:00Z", "temp": "3"},
    ]

    dataset = map_aemet_records(raw_records, "89070")

    assert dataset.station == "BASE"
    assert [sample.temperature for sample in dataset.samples] == [3.0]


def test_map_records_falls_back_to_station_id_when_name_is_missing() -> None:
    dataset = map_aemet_records(
        [{"fhora": "2026-07-01T12:00:00Z", "temp": "1"}],
        "89070",
    )
    assert dataset.station == "89070"


def test_map_records_rejects_non_list_payload() -> None:
    with pytest.raises(AemetResponseError) as raised_error:
        map_aemet_records({"not": "a list"}, "89070")
    assert raised_error.value.code == ErrorCode.AEMET_BAD_RESPONSE
