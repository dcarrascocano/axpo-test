"""FastAPI application factory, lifespan wiring and error handlers."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.responses import Response

from app.api.routes import router as weather_router
from app.config import Settings, get_settings
from app.core.exceptions import AppError, ErrorCode, ErrorMessage
from app.core.logging import configure_logging, get_logger, shutdown_logging
from app.services.aemet_client import AemetClient
from app.services.cache import DataStore, InMemoryDataStore, WeatherCache
from app.services.rate_limit import SqlRateLimiter
from app.services.refresh import WeatherRefreshScheduler
from app.services.refresh_lock import SqlRefreshLock
from app.services.refresh_state import SqlRefreshState
from app.services.sql_store import SqlDataStore, create_sql_engine
from app.services.tiered_store import TieredDataStore
from app.services.weather_service import WeatherService

logger = get_logger(__name__)


def _configure_application_logging(active_settings: Settings) -> None:
    """Configure logging with the API key and log sink token as secrets."""
    sink_url = (
        str(active_settings.log_sink_url)
        if active_settings.log_sink_url is not None
        else None
    )
    sink_token = (
        active_settings.log_sink_token.get_secret_value()
        if active_settings.log_sink_token is not None
        else None
    )
    secrets_to_redact = [active_settings.aemet_api_key.get_secret_value()]
    for optional_secret in (active_settings.api_key, active_settings.admin_api_key):
        if optional_secret is not None:
            secret_value = optional_secret.get_secret_value()
            if secret_value:
                secrets_to_redact.append(secret_value)
    configure_logging(
        level=active_settings.log_level.value,
        secrets=tuple(secrets_to_redact),
        sink_type=active_settings.log_sink_type,
        sink_url=sink_url,
        sink_token=sink_token,
        sink_timeout=active_settings.log_sink_timeout_seconds,
    )


def _build_data_store(
    active_settings: Settings, sql_engine: AsyncEngine
) -> DataStore:
    """Always use fast memory cache backed by persistent SQL storage."""
    memory_store = InMemoryDataStore(max_entries=active_settings.cache_max_entries)
    backup_store = SqlDataStore(engine=sql_engine)
    return TieredDataStore(memory_store, backup_store)


def _build_weather_cache(
    active_settings: Settings,
    data_store: DataStore,
    aemet_client: AemetClient,
) -> WeatherCache:
    """Build the weather cache with configured TTL and batching settings."""
    return WeatherCache(
        data_store,
        aemet_client,
        ttl_seconds=active_settings.cache_ttl_seconds,
        batch_max_days=active_settings.cache_batch_max_days,
        immutable_after_days=active_settings.cache_immutable_after_days,
    )


def _build_refresh_scheduler(
    active_settings: Settings,
    weather_cache: WeatherCache,
    refresh_lock: SqlRefreshLock,
    refresh_state: SqlRefreshState,
) -> WeatherRefreshScheduler:
    """Build the refresh scheduler with lock and shared state."""
    return WeatherRefreshScheduler(
        weather_cache,
        active_settings.refresh_station_ids,
        active_settings.refresh_lookback_days,
        active_settings.refresh_hour_local,
        refresh_lock=refresh_lock,
        lock_ttl_seconds=active_settings.refresh_lock_ttl_seconds,
        min_interval_seconds=active_settings.refresh_min_interval_seconds,
        state_store=refresh_state,
    )


async def _startup_application(application: FastAPI) -> None:
    """Initialize settings, logging and application services."""
    active_settings: Settings = application.state.settings or get_settings()
    application.state.settings = active_settings
    _configure_application_logging(active_settings)

    sql_engine = create_sql_engine(active_settings.database_url.get_secret_value())
    aemet_client = AemetClient(active_settings)
    data_store = _build_data_store(active_settings, sql_engine)
    weather_cache = _build_weather_cache(active_settings, data_store, aemet_client)
    rate_limiter = SqlRateLimiter(engine=sql_engine)
    refresh_lock = SqlRefreshLock(engine=sql_engine)
    refresh_state = SqlRefreshState(engine=sql_engine)
    refresh_scheduler = _build_refresh_scheduler(
        active_settings,
        weather_cache,
        refresh_lock,
        refresh_state,
    )

    application.state.sql_engine = sql_engine
    application.state.aemet_client = aemet_client
    application.state.data_store = data_store
    application.state.weather_cache = weather_cache
    application.state.weather_service = WeatherService(weather_cache)
    application.state.rate_limiter = rate_limiter
    application.state.refresh_lock = refresh_lock
    application.state.refresh_state = refresh_state
    application.state.refresh_scheduler = refresh_scheduler

    if active_settings.refresh_enabled:
        refresh_scheduler.start()

    logger.info(
        "Application started cache=tiered(memory+sql) refresh_enabled=%s log_sink_type=%s",
        active_settings.refresh_enabled,
        active_settings.log_sink_type.value,
    )


async def _shutdown_application(application: FastAPI) -> None:
    """Stop background work and release owned resources."""
    refresh_scheduler = getattr(application.state, "refresh_scheduler", None)
    rate_limiter = getattr(application.state, "rate_limiter", None)
    refresh_lock = getattr(application.state, "refresh_lock", None)
    refresh_state = getattr(application.state, "refresh_state", None)
    data_store = getattr(application.state, "data_store", None)
    sql_engine = getattr(application.state, "sql_engine", None)
    aemet_client = getattr(application.state, "aemet_client", None)

    if isinstance(refresh_scheduler, WeatherRefreshScheduler):
        await refresh_scheduler.stop()
    if isinstance(rate_limiter, SqlRateLimiter):
        await rate_limiter.aclose()
    if isinstance(refresh_lock, SqlRefreshLock):
        await refresh_lock.aclose()
    if isinstance(refresh_state, SqlRefreshState):
        await refresh_state.aclose()
    if isinstance(data_store, DataStore):
        await data_store.aclose()
    if isinstance(sql_engine, AsyncEngine):
        await sql_engine.dispose()
    if isinstance(aemet_client, AemetClient):
        await aemet_client.aclose()
    shutdown_logging()


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Build services on startup and release resources on shutdown."""
    await _startup_application(application)
    try:
        yield
    finally:
        await _shutdown_application(application)


async def handle_app_error(request: Request, error: AppError) -> JSONResponse:
    """Return a consistent JSON error payload for expected application errors."""
    log_method = logger.error if error.status_code >= 500 else logger.warning
    log_method(
        "Request failed method=%s path=%s code=%s status=%s message=%s",
        request.method,
        request.url.path,
        error.code.value,
        error.status_code,
        error.message,
    )
    return JSONResponse(
        status_code=error.status_code,
        content={
            "error": {
                "code": error.code.value,
                "message": error.message,
            }
        },
    )


def _validation_error_payload(
    validation_error: ValidationError | RequestValidationError,
) -> dict[str, object]:
    """Build a safe validation payload without echoing raw inputs."""
    details: list[dict[str, object]] = []
    for item in validation_error.errors():
        location = [str(part) for part in item.get("loc", ())]
        details.append(
            {
                "location": location,
                "message": str(item.get("msg", "Invalid value")),
                "type": str(item.get("type", "value_error")),
            }
        )
    return {
        "error": {
            "code": ErrorCode.INVALID_INPUT.value,
            "message": ErrorMessage.INVALID_INPUT.value,
            "details": details,
        }
    }


async def handle_pydantic_validation_error(
    _: Request, validation_error: ValidationError
) -> JSONResponse:
    """Translate Pydantic validation errors raised inside routes into 422."""
    return JSONResponse(
        status_code=422,
        content=_validation_error_payload(validation_error),
    )


async def handle_request_validation_error(
    _: Request, validation_error: RequestValidationError
) -> JSONResponse:
    """Translate FastAPI query/path validation errors into the same 422 shape."""
    return JSONResponse(
        status_code=422,
        content=_validation_error_payload(validation_error),
    )


async def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
    """Log unexpected failures and avoid leaking internal details to clients."""
    logger.error(
        "Unhandled error method=%s path=%s: %s",
        request.method,
        request.url.path,
        error,
        exc_info=(type(error), error, error.__traceback__),
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": ErrorCode.APP.value,
                "message": ErrorMessage.APP.value,
            }
        },
    )


def _register_exception_handlers(application: FastAPI) -> None:
    """Attach application and validation exception handlers."""
    application.add_exception_handler(
        AppError, handle_app_error  # type: ignore[arg-type]
    )
    application.add_exception_handler(
        ValidationError,
        handle_pydantic_validation_error,  # type: ignore[arg-type]
    )
    application.add_exception_handler(
        RequestValidationError,
        handle_request_validation_error,  # type: ignore[arg-type]
    )
    application.add_exception_handler(Exception, handle_unexpected_error)


async def add_security_headers(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Add basic hardening headers to every response."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


async def health_check() -> dict[str, str]:
    """Report that the API process is alive without exposing internals."""
    return {"status": "ok"}


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    application = FastAPI(
        title="AEMET Antarctic Weather API",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.settings = settings
    application.middleware("http")(add_security_headers)
    application.add_api_route(
        "/health",
        health_check,
        methods=["GET"],
        tags=["health"],
        summary="Health check",
    )
    application.include_router(weather_router)
    _register_exception_handlers(application)
    return application


app = create_app()
