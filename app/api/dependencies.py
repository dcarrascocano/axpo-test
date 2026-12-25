"""FastAPI dependencies reading shared services from application state."""

from __future__ import annotations

from fastapi import Request

from app.config import Settings
from app.core.exceptions import ServiceUnavailableError
from app.services.rate_limit import SqlRateLimiter
from app.services.refresh import WeatherRefreshScheduler
from app.services.weather_service import WeatherService


def get_weather_service(request: Request) -> WeatherService:
    """Build the WeatherService dependency from the FastAPI application state."""
    weather_service = getattr(request.app.state, "weather_service", None)
    if not isinstance(weather_service, WeatherService):
        raise ServiceUnavailableError()
    return weather_service


def get_app_settings(request: Request) -> Settings:
    """Read active settings from FastAPI application state."""
    active_settings = getattr(request.app.state, "settings", None)
    if not isinstance(active_settings, Settings):
        raise ServiceUnavailableError()
    return active_settings


def get_refresh_scheduler(request: Request) -> WeatherRefreshScheduler:
    """Read the refresh scheduler dependency from FastAPI application state."""
    refresh_scheduler = getattr(request.app.state, "refresh_scheduler", None)
    if not isinstance(refresh_scheduler, WeatherRefreshScheduler):
        raise ServiceUnavailableError()
    return refresh_scheduler


def get_rate_limiter(request: Request) -> SqlRateLimiter:
    """Read the SQL rate limiter dependency from FastAPI application state."""
    rate_limiter = getattr(request.app.state, "rate_limiter", None)
    if not isinstance(rate_limiter, SqlRateLimiter):
        raise ServiceUnavailableError()
    return rate_limiter
