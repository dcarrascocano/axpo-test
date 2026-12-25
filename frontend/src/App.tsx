import { useEffect, useRef, useState } from "react";

import { fetchWeather, triggerRefresh } from "./api";
import { QueryForm } from "./components/QueryForm";
import { WeatherChart } from "./components/WeatherChart";
import { WeatherTable } from "./components/WeatherTable";
import {
  ALL_FIELDS,
  INITIAL_QUERY,
  type QueryParams,
  type WeatherField,
  type WeatherResponse,
} from "./types";

function App() {
  const [query, setQuery] = useState<QueryParams>(INITIAL_QUERY);
  const [response, setResponse] = useState<WeatherResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [refreshMessage, setRefreshMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const initialLoadStarted = useRef(false);

  const loadWeather = async (activeQuery: QueryParams) => {
    if (activeQuery.stations.length === 0) {
      setErrorMessage("Select at least one station.");
      return;
    }
    setLoading(true);
    setErrorMessage(null);
    try {
      const nextResponse = await fetchWeather(activeQuery);
      setResponse(nextResponse);
    } catch (error) {
      setResponse(null);
      setErrorMessage(
        error instanceof Error ? error.message : "Unexpected request error",
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (initialLoadStarted.current) {
      return;
    }
    initialLoadStarted.current = true;
    void loadWeather(INITIAL_QUERY);
    // Initial load only; subsequent loads are explicit user actions.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleRefresh = async () => {
    setRefreshing(true);
    setRefreshMessage(null);
    setErrorMessage(null);
    try {
      const result = await triggerRefresh();
      const summary = `${result.status}: ${result.refreshed_blocks} refreshed, ${result.failed_blocks} failed (lookback ${result.lookback_days} days, stations: ${result.stations.join(", ")})`;
      if (result.status === "skipped") {
        setRefreshMessage(`Refresh ${summary}. Another worker or cooldown is active.`);
      } else {
        setRefreshMessage(`Refresh ${summary}. Reloading current query…`);
        await loadWeather(query);
      }
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : "Refresh request failed",
      );
    } finally {
      setRefreshing(false);
    }
  };

  const effectiveFields: WeatherField[] =
    query.fields.length > 0 ? query.fields : ALL_FIELDS;

  return (
    <div className="app-shell">
      <header className="app-header">
        <div>
          <h1>Axpo · AEMET Antarctic Weather Explorer</h1>
          <p>
            Historical measurements from Juan Carlos I and Gabriel de Castilla,
            aggregated in Europe/Madrid with DST-aware buckets.
          </p>
        </div>
        <div className="header-links">
          <a href="/docs" target="_blank" rel="noreferrer">
            OpenAPI / Swagger ↗
          </a>
          <a href="/health" target="_blank" rel="noreferrer">
            Health ↗
          </a>
        </div>
      </header>

      <main className="app-content">
        <QueryForm
          query={query}
          loading={loading}
          refreshing={refreshing}
          onChange={setQuery}
          onSubmit={() => void loadWeather(query)}
          onApplyPreset={(nextQuery) => void loadWeather(nextQuery)}
          onRefresh={() => void handleRefresh()}
        />

        {errorMessage && (
          <div className="banner banner-error" role="alert">
            <strong>Request error:</strong> {errorMessage}
          </div>
        )}

        {refreshMessage && (
          <div className="banner banner-info" role="status">
            <strong>Manual refresh:</strong> {refreshMessage}
          </div>
        )}

        {loading && <div className="loading">Loading weather data…</div>}

        {!loading && response && (
          <section className="results-section">
            <div className="results-summary">
              <span>
                <strong>Aggregation:</strong> {response.aggregation}
              </span>
              <span>
                <strong>Stations:</strong> {response.results.length}
              </span>
              <span>
                <strong>Fields:</strong> {effectiveFields.join(", ")}
              </span>
            </div>

            {response.results.map((stationResult, stationIndex) => (
              <article
                key={`${stationResult.station}-${stationIndex}`}
                className="station-card"
              >
                <div className="station-card-header">
                  <h2>{stationResult.station}</h2>
                  <span className="row-count">
                    {stationResult.data.length} row
                    {stationResult.data.length === 1 ? "" : "s"}
                  </span>
                </div>

                {stationResult.error ? (
                  <div className="station-error" role="alert">
                    <strong>{stationResult.error.code}</strong>:{" "}
                    {stationResult.error.message}
                  </div>
                ) : (
                  <>
                    <WeatherChart
                      records={stationResult.data}
                      fields={effectiveFields}
                    />
                    <WeatherTable
                      records={stationResult.data}
                      fields={effectiveFields}
                    />
                  </>
                )}
              </article>
            ))}
          </section>
        )}
      </main>

      <footer className="app-footer">
        <span>
          Data source: AEMET OpenData · Backend FastAPI · Timezone
          Europe/Madrid
        </span>
      </footer>
    </div>
  );
}

export default App;
