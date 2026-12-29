"""Common foundation schemas for health, system status, and structured errors."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel


class ErrorResponse(BaseModel):
    """Standardized API error payload."""

    error: str
    message: str
    details: dict[str, Any] | None = None
    timestamp: datetime


class HealthResponse(BaseModel):
    """Backend health check response."""

    status: Literal["ok", "degraded"]
    service: str
    version: str
    environment: str
    database: Literal["connected", "disconnected"]
    timestamp: datetime


class SystemStatusResponse(BaseModel):
    """Non-sensitive runtime diagnostic response for desktop dashboard."""

    service: str
    version: str
    environment: str
    api_prefix: str
    python_version: str
    platform: str
    database_dialect: str
    database_connected: bool
    uptime_seconds: float
    timestamp: datetime
