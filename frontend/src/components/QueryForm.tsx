import type { FormEvent } from "react";

import {
  AGGREGATION_OPTIONS,
  ALL_FIELDS,
  FIELD_LABELS,
  STATION_OPTIONS,
  type Aggregation,
  type QueryParams,
  type WeatherField,
} from "../types";

interface QueryFormProps {
  query: QueryParams;
  loading: boolean;
  refreshing: boolean;
  onChange: (query: QueryParams) => void;
  onSubmit: () => void;
  onApplyPreset: (query: QueryParams) => void;
  onRefresh: () => void;
}

function normalizeDateTimeInput(rawValue: string): string {
  if (!rawValue) {
    return rawValue;
  }
  if (rawValue.length === 16) {
    return `${rawValue}:00`;
  }
  return rawValue.slice(0, 19);
}

export function QueryForm({
  query,
  loading,
  refreshing,
  onChange,
  onSubmit,
  onApplyPreset,
  onRefresh,
}: QueryFormProps) {
  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    onSubmit();
  };

  const toggleStation = (stationId: string, checked: boolean) => {
    const nextStations = checked
      ? [...query.stations, stationId]
      : query.stations.filter((id) => id !== stationId);
    onChange({ ...query, stations: nextStations });
  };

  const toggleField = (field: WeatherField, checked: boolean) => {
    const nextFields = checked
      ? [...query.fields, field]
      : query.fields.filter((item) => item !== field);
    onChange({ ...query, fields: nextFields });
  };

  const applyPreset = (
    preset: Pick<QueryParams, "start" | "end" | "stations" | "aggregation" | "fields">,
  ) => {
    const nextQuery = { ...query, ...preset };
    onChange(nextQuery);
    onApplyPreset(nextQuery);
  };

  return (
    <form className="query-form" onSubmit={handleSubmit}>
      <div className="form-row presets">
        <span className="presets-label">Quick presets:</span>
        <button
          type="button"
          className="button-ghost"
          onClick={() =>
            applyPreset({
              start: "2025-01-15T00:00:00",
              end: "2025-01-16T00:00:00",
              stations: ["89064", "89070"],
              aggregation: "hourly",
              fields: [...ALL_FIELDS],
            })
          }
        >
          Real sample (2025)
        </button>
        <button
          type="button"
          className="button-ghost"
          onClick={() =>
            applyPreset({
              start: "2026-10-25T01:00:00",
              end: "2026-10-25T04:00:00",
              stations: ["89064"],
              aggregation: "hourly",
              fields: ["temperature", "pressure"],
            })
          }
        >
          DST fall-back demo
        </button>
        <button
          type="button"
          className="button-ghost"
          onClick={() =>
            applyPreset({
              start: "2026-03-29T00:00:00",
              end: "2026-03-29T05:00:00",
              stations: ["89064"],
              aggregation: "hourly",
              fields: ["temperature"],
            })
          }
        >
          DST spring-forward demo
        </button>
      </div>

      <div className="form-grid">
        <label className="field">
          <span>Start (ISO 8601, Europe/Madrid if no offset)</span>
          <input
            type="datetime-local"
            step="1"
            required
            value={query.start}
            onChange={(event) =>
              onChange({
                ...query,
                start: normalizeDateTimeInput(event.target.value),
              })
            }
          />
        </label>

        <label className="field">
          <span>End (exclusive)</span>
          <input
            type="datetime-local"
            step="1"
            required
            value={query.end}
            onChange={(event) =>
              onChange({
                ...query,
                end: normalizeDateTimeInput(event.target.value),
              })
            }
          />
        </label>

        <label className="field">
          <span>Aggregation</span>
          <select
            value={query.aggregation}
            onChange={(event) =>
              onChange({
                ...query,
                aggregation: event.target.value as Aggregation,
              })
            }
          >
            {AGGREGATION_OPTIONS.map((aggregation) => (
              <option key={aggregation} value={aggregation}>
                {aggregation}
              </option>
            ))}
          </select>
        </label>

        <fieldset className="field checks">
          <legend>Stations</legend>
          {STATION_OPTIONS.map((station) => {
            const isChecked = query.stations.includes(station.id);
            return (
              <label key={station.id} className="check-label">
                <input
                  type="checkbox"
                  checked={isChecked}
                  disabled={isChecked && query.stations.length === 1}
                  onChange={(event) =>
                    toggleStation(station.id, event.target.checked)
                  }
                />
                <span>
                  {station.label} <code>{station.id}</code>
                </span>
              </label>
            );
          })}
        </fieldset>

        <fieldset className="field checks">
          <legend>Fields (empty = all)</legend>
          {ALL_FIELDS.map((field) => (
            <label key={field} className="check-label">
              <input
                type="checkbox"
                checked={query.fields.includes(field)}
                onChange={(event) => toggleField(field, event.target.checked)}
              />
              <span>{FIELD_LABELS[field]}</span>
            </label>
          ))}
        </fieldset>
      </div>

      <div className="form-actions">
        <button type="submit" className="button-primary" disabled={loading}>
          {loading ? "Loading…" : "Load weather"}
        </button>
        <button
          type="button"
          className="button-secondary"
          onClick={onRefresh}
          disabled={refreshing}
          title="POST /weather/refresh: forces recent days refresh from AEMET"
        >
          {refreshing ? "Refreshing…" : "Refresh now"}
        </button>
      </div>
    </form>
  );
}
