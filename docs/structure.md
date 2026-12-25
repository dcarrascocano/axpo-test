# Project Structure

Living index of project files. Update when files are created or changed.

## Quick status

- **Done:** FastAPI API (`GET /weather`, `POST /weather/refresh`, `GET /health`), optional API/admin-key auth + shared SQL rate limit, DST-safe Europe/Madrid aggregation, two-tier cache (memory + SQL backup), AEMET batch window coalescing, stale-if-error, distributed refresh lock + shared cooldown state, partial station results, structured/redacted logging sinks, React+TypeScript frontend, Docker/Compose, GitHub Actions CI.
- **Tests:** 195 unit + 23 acceptance + 2 real-AEMET integration (opt-in, skipped by default) = 220 passed / 2 skipped.
- **Quality:** `uv run ruff check app tests alembic`, `uv run mypy app`, `uv run pytest -q`.

## Main flow

`app/main.py:[lifespan/create_app] -> app/api/routes.py:[get_weather] -> app/services/weather_service.py:[get_weather_data] -> app/services/cache.py:[get_range/_resolve_day_entries/_get_or_fetch_window] -> app/services/aemet_client.py:[fetch_station_data] -> app/domain/mapping.py:[map_aemet_records] -> app/domain/aggregation.py:[aggregate_samples]`

- Manual refresh: `app/api/routes.py:[trigger_manual_refresh] -> app/services/refresh.py:[WeatherRefreshScheduler.refresh_once] -> app/services/cache.py:[refresh_day]`.
- Scheduled refresh: `app/services/refresh.py:[start/run_forever/refresh_once]` (distributed lock + shared cooldown state).

## Project tree (source)

```text
.
├── .env.example
├── .dockerignore
├── .github/workflows/ci.yml
├── .gitignore
├── alembic.ini
├── alembic/
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
│       ├── 0001_weather_blocks.py
│       ├── 0002_refresh_locks.py
│       ├── 0003_refresh_state.py
│       └── 0004_rate_limit_counters.py
├── app/
│   ├── main.py
│   ├── config.py
│   ├── api/{dependencies.py,routes.py,security.py}
│   ├── core/{exceptions.py,logging/*}
│   ├── domain/{aggregation.py,mapping.py,stations.py,timezones.py}
│   ├── models/{base.py,weather_block.py,refresh_lock.py,refresh_state.py,rate_limit_counter.py}
│   ├── schemas/{weather.py,refresh.py}
│   └── services/{aemet_client.py,cache.py,sql_store.py,tiered_store.py,refresh.py,refresh_lock.py,refresh_state.py,rate_limit.py,weather_service.py}
├── compose.yaml
├── Dockerfile
├── docs/structure.md
├── frontend/{Dockerfile,nginx.conf,package.json,src/*}
├── Makefile
├── pyproject.toml
├── README.md
├── tests/{unit,acceptance,integration}
└── uv.lock
```

## Root / ops

- `pyproject.toml`: project metadata, runtime/dev deps, pytest/ruff/mypy config (`mypy` strict).
- `uv.lock`: locked dependencies (`uv sync --frozen`).
- `Makefile`: common commands (`run`, `lint`, `typecheck`, `test*`, `migrate`, `docker-*`).
- `Dockerfile`: Python 3.13 + pinned `uv`, non-root image, runs `alembic upgrade head` then `uvicorn`.
- `compose.yaml`: `db` (Postgres 16) + `api` (FastAPI) + `frontend` (Nginx build).
- `.dockerignore`: excludes secrets/local data/caches/docs/tests/challenge files from Docker build context.
- `.env.example`: safe env template (AEMET, cache/DB, refresh, auth/rate-limit, log sink).
- `.github/workflows/ci.yml`: CI (ruff, mypy, Alembic smoke on SQLite, pytest) + frontend build.
- `alembic.ini` / `alembic/env.py` / `alembic/script.py.mako`: Alembic config/env/template; DB URL comes from env.

## Backend (`app/`)

- `app/main.py`: FastAPI app factory + lifespan wiring (settings/logging, shared SQL engine, AEMET client, tiered cache, weather service, rate limiter, refresh lock/state/scheduler), exception handlers, `/health`, router registration.
- `app/config.py`: `Settings` (`pydantic-settings`), env validation/defaults (`SecretStr` for secrets), refresh/auth/rate-limit/log/cache settings.
- `app/api/dependencies.py`: FastAPI dependencies from `app.state` (`weather_service`, `settings`, `refresh_scheduler`, `rate_limiter`).
- `app/api/security.py`: `require_api_key`, `require_admin_api_key`, `enforce_rate_limit`; constant-time key compare; client id uses API-key hash only when auth enabled.
- `app/api/routes.py`: `GET /weather` (validate query/range, aggregate response) and `POST /weather/refresh` (admin-protected manual refresh).
- `app/core/exceptions.py`: centralized `ErrorCode`/`ErrorMessage` + `AppError` hierarchy (validation/config/AEMET/auth/rate-limit/store/service errors).
- `app/core/logging/*`: redacting formatter, logging setup, queue-based external sink handlers (`generic`, `splunk_hec`, `elasticsearch`).
- `app/domain/timezones.py`: Europe/Madrid timezone helpers, ISO parsing, DST-safe local day/hour/month boundaries.
- `app/domain/aggregation.py`: `Aggregation`/`WeatherField`, sample model, DST-safe bucket aggregation (`[start, end)`).
- `app/domain/mapping.py`: maps raw AEMET payload records to domain `StationDataset` samples.
- `app/domain/stations.py`: supported station IDs and alias normalization.
- `app/models/*`: SQLAlchemy models (`WeatherBlock`, `RefreshLock`, `RefreshState`, `RateLimitCounter`).
- `app/schemas/weather.py`: request/response schemas and validation (`WeatherQuery`, `WeatherResponse`, etc.).
- `app/schemas/refresh.py`: manual refresh response schema.
- `app/services/aemet_client.py`: async AEMET client (two-step fetch, retries/backoff, SSRF-safe `datos` URL validation).
- `app/services/cache.py`: `DataStore` interface, in-memory LRU store, `WeatherCache` (day blocks, batching windows, single-flight, stale-if-error).
- `app/services/sql_store.py`: SQLAlchemy async block store (upsert/get/clear), JSON payload (de)serialization.
- `app/services/tiered_store.py`: memory-first + SQL-backup store with tolerant fallback on SQL errors.
- `app/services/refresh_lock.py`: distributed SQL refresh lock.
- `app/services/refresh_state.py`: shared SQL refresh state (last successful refresh timestamp).
- `app/services/rate_limit.py`: shared SQL fixed-window rate limiter.
- `app/services/refresh.py`: refresh scheduler/cycle logic (cooldown, lock, per-station/day refresh).
- `app/services/weather_service.py`: orchestrates station queries, aggregation, and partial-error responses.

## Frontend (`frontend/`)

- `frontend/src/App.tsx`: page state, load/refresh actions, result rendering.
- `frontend/src/api.ts`: API calls (`/weather`, `/weather/refresh`) and error parsing.
- `frontend/src/types.ts`: frontend types/constants (`QueryParams`, field labels, defaults).
- `frontend/src/components/QueryForm.tsx`: query form + presets + manual refresh button.
- `frontend/src/components/WeatherChart.tsx`: native SVG charts (one panel per field/scale).
- `frontend/src/components/WeatherTable.tsx`: paginated results table.
- `frontend/src/styles.css`: UI styles.
- `frontend/nginx.conf`: serves SPA and proxies API paths to backend.
- `frontend/Dockerfile`: Node build + Nginx runtime image.

## Tests (`tests/`)

- `tests/unit/`: module-level unit tests (domain, cache/stores, services, API routes, config, logging, security/rate-limit).
- `tests/acceptance/`: end-to-end API tests with mocked AEMET (`respx`), including DST, cache/SQL, refresh, auth/rate-limit.
- `tests/integration/`: real AEMET + SQLite backup tests (opt-in via `RUN_INTEGRATION_TESTS=1`).
