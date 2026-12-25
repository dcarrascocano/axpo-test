"""Real AEMET integration tests (require RUN_INTEGRATION_TESTS=1 and API key)."""

from __future__ import annotations

import math
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.mapping import map_aemet_records
from app.services.aemet_client import AemetClient

pytestmark = pytest.mark.integration


async def test_real_aemet_client_fetches_and_maps_station_data(
    integration_settings,
) -> None:
    client = AemetClient(integration_settings)
    try:
        raw_records = await client.fetch_station_data(
            "89064",
            datetime(2025, 1, 15, 0, 0, tzinfo=UTC),
            datetime(2025, 1, 15, 1, 0, tzinfo=UTC),
        )
    finally:
        await client.aclose()

    dataset = map_aemet_records(raw_records, "89064")

    assert len(raw_records) > 0
    assert dataset.station.strip()
    assert len(dataset.samples) > 0
    for sample in dataset.samples:
        assert sample.datetime.utcoffset() == timedelta(hours=1)
    assert any(sample.temperature is not None for sample in dataset.samples)


def test_real_weather_endpoint_end_to_end_persists_backup(
    integration_settings,
    integration_client,
) -> None:
    response = integration_client.get(
        "/weather",
        params={
            "start": "2025-01-15T01:00:00",
            "end": "2025-01-15T02:00:00",
            "station": "89064",
            "aggregation": "hourly",
            "fields": ["temperature", "pressure"],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["aggregation"] == "hourly"
    assert len(body["results"]) == 1
    station_result = body["results"][0]
    assert station_result["station"].strip()
    assert len(station_result["data"]) == 1
    row = station_result["data"][0]
    assert set(row) == {"datetime", "temperature", "pressure"}
    assert row["datetime"] == "2025-01-15T01:00:00+01:00"
    assert row["temperature"] is not None and math.isfinite(row["temperature"])
    assert row["pressure"] is not None and math.isfinite(row["pressure"])

    database_path = integration_settings.database_url.get_secret_value().replace(
        "sqlite+aiosqlite:///", ""
    )
    connection = sqlite3.connect(database_path)
    try:
        stored_row = connection.execute(
            "SELECT station_id, local_day, station_name FROM weather_blocks"
        ).fetchone()
    finally:
        connection.close()
    assert stored_row is not None
    assert stored_row[0] == "89064"
    assert stored_row[1] == "2025-01-15"
