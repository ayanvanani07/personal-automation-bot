"""Common foundation schemas for health, system status, pagination, and errors."""

from datetime import datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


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


class PaginationParams(BaseModel):
    """Validated offset/limit pagination parameters."""

    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class PaginatedResponse(BaseModel, Generic[T]):
    """Generic paginated collection response."""

    items: list[T]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
