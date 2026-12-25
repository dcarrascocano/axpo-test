# AEMET Antarctic Weather API

Python 3.13 + FastAPI service that queries the public AEMET OpenData API for the Spanish Antarctic stations, normalizes measurements to `Europe/Madrid`, aggregates them by local hour/day/month, and protects the upstream API with block caching, single-flight, stale-if-error, and scheduled daily refresh.

## Requirements

- Python 3.13 or later (managed with `uv`).
- Personal AEMET OpenData API key (`AEMET_API_KEY`). Request it at https://opendata.aemet.es/centrodedescargas/inicio using a personal email address.

## Installation and configuration

```bash
uv sync
cp .env.example .env
# edit .env and set AEMET_API_KEY
uv run alembic upgrade head
```

`uv sync` creates `.venv` with Python 3.13 and the dependencies declared in `pyproject.toml`.

**`uv run alembic upgrade head` is mandatory before the first startup**, both with the default SQLite backup and with PostgreSQL: it creates the `weather_blocks`, `refresh_locks`, `refresh_state` and `rate_limit_counters` tables. The application does not run migrations on startup; without them the SQL backup/refresh would fail (the API would still serve from memory, but with errors in the console).

### Two-tier cache (memory + SQL backup) and migrations

The application always uses `TieredDataStore`: it reads from memory first and also stores every block in SQL as a persistent backup/registry. For long ranges (e.g. `aggregation=monthly`), consecutive missing/expired days are grouped into windows of up to `CACHE_BATCH_MAX_DAYS` (30 by default) in a single AEMET call and then split by local day; `MAX_QUERY_RANGE_DAYS` (120 by default) limits the maximum range and returns 422 when exceeded. By default the backup is local SQLite (`DATABASE_URL=sqlite+aiosqlite:///./axpo_local.db`). For PostgreSQL, change `.env`:

```env
DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/axpo
```

and run `uv run alembic upgrade head` again. Alembic migrations: `alembic revision --autogenerate -m "..."`, `alembic upgrade head`, `alembic downgrade -1`.

## Execution

```bash
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

There is also a `Makefile` with shortcuts (`make help` lists them):

```bash
make sync              # uv sync
make run               # apply migrations + uvicorn --reload
make lint              # ruff check app tests alembic
make typecheck         # mypy app (strict)
make test              # pytest (unit + acceptance; integration skipped)
make test-unit         # pytest tests/unit
make test-acceptance   # pytest tests/acceptance
make test-integration  # real AEMET pytest (RUN_INTEGRATION_TESTS=1)
make migrate           # alembic upgrade head using .env
make migration NAME="description"  # alembic revision --autogenerate
make docker-up         # docker compose up -d --build (api + db + frontend)
make docker-down       # docker compose down
make docker-logs       # api container logs
make frontend-build    # build frontend image standalone
make clean             # clean Python caches
```

### Docker / Docker Compose

```bash
# API + PostgreSQL + Frontend; uses AEMET_API_KEY from .env/environment
docker compose up --build
```

- The API image is non-root, pins `uv` to `0.9.13` for reproducible builds, installs dependencies with `uv sync --frozen --no-dev`, and runs `alembic upgrade head` before `uvicorn` on startup.
- The frontend image builds with Node 20 (`npm ci && npm run build`) and serves via Nginx on `http://127.0.0.1:3001`, proxying `/weather`, `/health`, `/docs` and `/openapi.json` to the API container.
- Swagger: `http://127.0.0.1:8000/docs`; Frontend UI: `http://127.0.0.1:3001/`; stop with `docker compose down` (or `down -v` to remove the PostgreSQL volume).
- Default local PostgreSQL credentials (`axpo`/`axpo_dev_password`); override with `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`.
- API image only: `docker build -t axpo-weather-api .` and `docker run --rm -p 8000:8000 -e AEMET_API_KEY=... axpo-weather-api`.
- Frontend image only: `make frontend-build` (or `docker build -t axpo-frontend ./frontend`).

- API: `GET http://127.0.0.1:8000/weather`
- Health: `GET http://127.0.0.1:8000/health`
- OpenAPI/Swagger: `http://127.0.0.1:8000/docs` (includes ready-to-use query examples for ISO 8601 dates, stations, aggregation, fields, and response examples)
- Frontend (Part 2): `http://127.0.0.1:3001/` when using Docker Compose

### Frontend (optional Part 2)

React + TypeScript + Vite single-page UI in `frontend/`:

- Form for `start`/`end` (`datetime-local` -> ISO), station checkboxes (JCI/GdC), aggregation and fields.
- Quick presets: real AEMET sample (24-hour series) and DST fall-back/spring-forward demos; clicking a preset loads it immediately.
- `Refresh now` button calling `POST /weather/refresh`.
- Per-station results with one independent native SVG panel per field (small multiples, own Y scale), paginated table (20 rows per page with Previous/Next navigation) and partial-error display.
- Local development (requires Node 20+): `cd frontend && npm ci && npm run dev` on `http://127.0.0.1:5173` (Vite proxies `/weather`, `/health`, `/docs` to `http://127.0.0.1:8000`).
- Recommended without modern Node on host: `docker compose up --build` and open `http://127.0.0.1:3001/`.

Example (`89064` Juan Carlos I and `89070` Gabriel de Castilla):

```bash
curl -G "http://127.0.0.1:8000/weather" \
  --data-urlencode "start=2026-10-25T01:00:00" \
  --data-urlencode "end=2026-10-25T04:00:00" \
  --data-urlencode "station=89064" \
  --data-urlencode "aggregation=hourly" \
  --data-urlencode "fields=temperature" \
  --data-urlencode "fields=pressure"
```

### `GET /weather` parameters

| Parameter | Required | Description |
|---|---|---|
| `start`, `end` | yes | ISO 8601 `YYYY-MM-DDTHH:MM:SS`; with an offset the instant is respected; without an offset it is interpreted as `Europe/Madrid`. Range `[start, end)`. |
| `station` | yes | One or more IDs or aliases; repeatable parameter or comma-separated (max. 10). `89064`/`Juan Carlos I`/`JCI` and `89070`/`Gabriel de Castilla`/`GDC`; also `89064R`/`89064RA`. An unknown ID returns `404 station_not_found`; an AEMET `404` for a valid station means no data in that range and is returned as `null`. |
| `aggregation` | no | `none` (default), `hourly`, `daily` or `monthly`. |
| `fields` | no | Zero or more of `temperature`, `pressure`, `wind_speed`; repeatable or comma-separated. If omitted, all three are returned. |

Output rules:

- All timestamps are returned in `Europe/Madrid` with UTC offset (`2026-10-25T02:00:00+02:00`).
- Aggregation buckets follow Madrid local time; DST transitions handle repeated hours (`02:00+02:00` and `02:00+01:00`), non-existent hours, and 23/25-hour days.
- Averages ignore missing values; an interval with no data for a field returns `null`.
- Only requested fields are serialized.

Response example (`aggregation=hourly`, autumn DST fall-back):

```json
{
  "aggregation": "hourly",
  "results": [
    {
      "station": "JUAN CARLOS I",
      "data": [
        {
          "datetime": "2026-10-25T02:00:00+02:00",
          "temperature": -1.4,
          "pressure": 987.2
        },
        {
          "datetime": "2026-10-25T02:00:00+01:00",
          "temperature": -1.6,
          "pressure": 987.0
        }
      ]
    }
  ]
}
```

Errors use a uniform shape:

```json
{"error": {"code": "aemet_unavailable", "message": "AEMET service unavailable"}}
```

Validation errors add `details` with `location`, `message`, and `type`.

**Partial results:** when several stations are requested and only some fail, the response is `200` with the successful stations and, for failed ones, `data: []` and `error: {"code","message"}`. If all stations fail, the global HTTP error is returned (503/502/404...).

### Manual refresh: `POST /weather/refresh`

Triggers an immediate refresh cycle from AEMET for the configured stations and recent lookback window (`REFRESH_STATIONS`, `REFRESH_LOOKBACK_DAYS`), updating memory + SQL backup. It uses the same distributed lock as the scheduler, so concurrent manual/background cycles are skipped safely. A successful manual refresh also starts the cooldown (`REFRESH_MIN_INTERVAL_SECONDS`): if the scheduled daily run falls within that window, it is skipped and waits for the next scheduled run. Manual calls themselves ignore the cooldown.

```bash
curl -X POST "http://127.0.0.1:8000/weather/refresh"
```

Example response:

```json
{
  "status": "completed",
  "refreshed_blocks": 3,
  "failed_blocks": 0,
  "lookback_days": 3,
  "stations": ["89064", "89070"]
}
```

- `status`: `completed` (cycle ran; check `failed_blocks` for upstream failures) or `skipped` (another worker holds the refresh lock).
- If the lock backend is unavailable, returns `503 service_unavailable`.

### Authentication and rate limiting (optional, disabled by default)

Enable in `.env` (both keys required when `API_AUTH_ENABLED=true`):

```env
API_AUTH_ENABLED=true
API_KEY=public-client-key
ADMIN_API_KEY=admin-refresh-key
RATE_LIMIT_REQUESTS_PER_MINUTE=60
```

- `GET /weather` requires header `X-API-Key: <API_KEY>` when auth is enabled; otherwise `401 unauthorized`.
- `POST /weather/refresh` requires the admin key (`ADMIN_API_KEY`); otherwise `401 unauthorized` (message distinguishes admin key).
- Rate limit (when `RATE_LIMIT_REQUESTS_PER_MINUTE > 0`) is a shared SQL fixed-minute counter per client (`sha256` of API key when present, otherwise client IP) + method + path in table `rate_limit_counters`; exceeded requests return `429 rate_limited`. Disabled with `0`. If the SQL limiter backend fails, requests are allowed with a warning (fail-open).
- `/health`, `/docs` and `/openapi.json` remain public. The demo frontend is configured for the default public mode; if auth is enabled, send the key via proxy/UI configuration or keep auth disabled for the demo.

## Environment variables

See `.env.example`. No `.env` file is required to run `pytest`.

| Variable | Default | Purpose |
|---|---|---|
| `AEMET_API_KEY` | required | Personal AEMET API key (sent in the `api_key` header, never logged). |
| `AEMET_BASE_URL` | `https://opendata.aemet.es/opendata` | AEMET API base URL. |
| `CACHE_TTL_SECONDS` | `1800` | TTL for current/future/recent/empty blocks; old non-empty blocks are immutable after the safety window. |
| `CACHE_MAX_ENTRIES` | `5000` | Maximum number of in-memory cache blocks (LRU). |
| `CACHE_BATCH_MAX_DAYS` | `30` | Maximum local days grouped per AEMET call (1-90). |
| `CACHE_IMMUTABLE_AFTER_DAYS` | `2` | Minimum age for an old non-empty block to be immutable; recent and empty blocks use TTL. |
| `MAX_QUERY_RANGE_DAYS` | `120` | Maximum range allowed by `GET /weather` (422 if exceeded). |
| `DATABASE_URL` | `sqlite+aiosqlite:///./axpo_local.db` | Async SQL backup URL (`postgresql+asyncpg://` or `sqlite+aiosqlite://`). |
| `API_AUTH_ENABLED` | `false` | Enable `X-API-Key` auth for `/weather` and admin auth for `/weather/refresh`. |
| `API_KEY` | empty | Public API key for `GET /weather` (required if auth enabled). |
| `ADMIN_API_KEY` | empty | Admin API key for `POST /weather/refresh` (required if auth enabled). |
| `RATE_LIMIT_REQUESTS_PER_MINUTE` | `0` | Shared SQL per-client rate limit (0 disables it). |
| `HTTP_TIMEOUT_SECONDS` | `10` | AEMET HTTP timeout. |
| `HTTP_MAX_RETRIES` | `2` | Retries with backoff for timeout/429/5xx/network errors. |
| `REFRESH_ENABLED` | `true` | Enable daily background refresh. |
| `REFRESH_HOUR_LOCAL` | `6` | Madrid local hour for daily refresh (0-23). |
| `REFRESH_LOOKBACK_DAYS` | `3` | Recent local days to refresh (today included). |
| `REFRESH_LOCK_TTL_SECONDS` | `900` | Distributed refresh lock expiry (`refresh_locks`). |
| `REFRESH_MIN_INTERVAL_SECONDS` | `3600` | Cooldown after a successful cycle (shared across workers via `refresh_state`); scheduled refresh is skipped within this window (manual calls ignore it). |
| `REFRESH_STATIONS` | `89064,89070` | Stations to refresh. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`. |
| `LOG_SINK_TYPE` | `none` | `none`, `generic`, `splunk_hec`, `elasticsearch`. |
| `LOG_SINK_URL` | empty | HTTPS collector URL (required when sink is not `none`). |
| `LOG_SINK_TOKEN` | empty | Collector token (Bearer/ApiKey; required for `splunk_hec`). |
| `LOG_SINK_TIMEOUT_SECONDS` | `2` | Collector send timeout. |

Supported external sinks (disabled by default, sent through a queue in a background thread without blocking the app; secrets are redacted before sending):

- `generic`: JSON webhook; optional `Authorization: Bearer <token>` header.
- `splunk_hec`: HEC `LOG_SINK_URL` (e.g. `https://host:8088/services/collector/event`), envelope `{"time","source","sourcetype","event"}` and `Authorization: Splunk <token>` header.
- `elasticsearch`: document endpoint `LOG_SINK_URL` (e.g. `https://host:9200/index/_doc`), document with `@timestamp`, `log.level`, `logger.name`, `service.name`, and `Authorization: ApiKey <token>` header.

## Main flow

`app/main.py: [create_app -> lifespan] -> app/api/routes.py: [get_weather] -> app/services/weather_service.py: [get_weather_data] -> app/services/cache.py: [get_range -> get_or_fetch] -> app/services/aemet_client.py: [fetch_station_data -> _get_json] -> app/domain/mapping.py: [map_aemet_records] -> app/domain/aggregation.py: [aggregate_samples]`

- `refresh.py`: `app/services/refresh.py: [WeatherRefreshScheduler.refresh_once] -> app/services/cache.py: [refresh_day]`.
- `logging`: `app/core/logging: [configure_logging] -> app/core/logging/sinks: [build_sink_handler]`.
- File catalog: `docs/structure.md`.

### Why stdlib `zoneinfo` instead of pandas/Polars for aggregation

At 10-minute resolution (144 rows/day/station), in-memory aggregation takes <1 ms in pure Python—orders of magnitude smaller than upstream HTTP/SQL I/O. Using `datetime` + `zoneinfo` keeps the container footprint minimal, guarantees strict static typing (`float | None` without `NaN`-to-JSON serialization pitfalls), and makes DST boundary semantics (`[start, end)`, 23 h/25 h days, empty-bucket grids) explicit.

If requirements evolved toward multi-year analytical queries across hundreds of stations, rolling windows, quantiles, or interpolation, the `aggregate_samples` domain function can be swapped for **Polars** (`group_by_dynamic` + `upsample`) or pandas (`tz_convert("Europe/Madrid").resample("1h" | "1D" | "1MS")`).

If choosing between the two, I would pick **Polars**:

- **Excellent:** it natively distinguishes `null` from `NaN` (key to returning `null` for intervals with no data).
- **Fast and lightweight:** multi-threaded Rust engine with lazy evaluation, lower memory footprint, and a clean fit with strict typing.

## Tests and quality

```bash
uv run pytest
uv run ruff check app tests alembic
uv run mypy app

# Real AEMET integration tests (require AEMET_API_KEY in .env/environment)
RUN_INTEGRATION_TESTS=1 uv run pytest tests/integration -q
```

The suite is split into:

- `tests/unit/`: 197 unit tests per module (timezones, aggregation, mapping, stations/aliases, cache, TieredStore, SQL store, refresh lock/state/cooldown, rate limit, auth, AEMET client, service, refresh, routes, config, logging, and exceptions).
- `tests/acceptance/`: 23 end-to-end acceptance tests against `GET /weather` and `POST /weather/refresh` (only AEMET HTTP is mocked with `respx`), covering DST, queries, aliases, unknown-station 404s, memory + SQL cache, controlled errors, partial results, manual refresh, API key auth and rate limiting.
- `tests/integration/`: 2 real AEMET + SQLite backup tests; skipped unless `RUN_INTEGRATION_TESTS=1` and a key are available.

### CI

`.github/workflows/ci.yml` runs on every push/PR with Python 3.13: `uv sync --frozen`, `ruff check app tests alembic`, `mypy app` in strict mode, an Alembic migration smoke test on SQLite, and `uv run pytest -q`. A second job builds the frontend with Node 20 (`npm ci && npm run build`, including TypeScript type-check).

## Known limitations and future improvements

- **Two-tier cache:** fast per-process memory + shared SQL backup via PostgreSQL/SQLite (`alembic upgrade head`). If SQL fails or migrations are missing, the API keeps serving from memory and logs warnings. In multi-worker deployments, daily refresh uses a distributed lock (`refresh_locks`, `REFRESH_LOCK_TTL_SECONDS`) so only one worker runs each cycle; the others skip it.
- **Authentication/rate limiting:** optional API key + admin key auth and shared SQL rate limit are implemented but disabled by default to keep the demo frictionless. In production they should be enabled (and ideally OAuth/Key Vault); the demo frontend does not send API keys yet, and `POST /weather/refresh` remains a privileged operation that bypasses the cooldown by design.
- **Partial results:** implemented; if all stations fail, the global HTTP error is preserved.
- **Sequential refresh:** large station/day lists would benefit from configurable spacing/rate limiting toward AEMET.
- **Log shipping one record at a time:** batching/OTLP or an intermediate collector (Fluent Bit/Logstash) could be added in front of Splunk/Elasticsearch.
- **AEMET data:** the upstream API may rate-limit (429) or be slow; cache, retries, and stale-if-error cover the basics. Verified manually against the real API with a key and covered by opt-in integration tests (`RUN_INTEGRATION_TESTS=1`).
