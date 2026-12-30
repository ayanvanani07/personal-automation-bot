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


class DatabaseBackupItem(BaseModel):
    """Metadata for a single SQLite database backup file."""

    filename: str
    reason: str
    size_bytes: int = Field(ge=0)
    sha256: str
    integrity_ok: bool
    created_at: datetime


class DatabaseRestoreResponse(BaseModel):
    """Summary returned after verifying and restoring a SQLite backup."""

    restored_from: str
    pre_restore_backup: str | None = None
    integrity_ok: bool
    restored_at: datetime


class SystemDiagnosticsResponse(BaseModel):
    """Redacted diagnostic report suitable for Settings UI and support export."""

    service: str
    version: str
    environment: str
    debug_mode: bool
    packaged: bool
    python_version: str
    platform: str
    uptime_seconds: float
    database: dict[str, Any]
    storage: dict[str, Any]
    subsystems: dict[str, Any]
    recent_logs: list[str]
    recent_audit_events: list[dict[str, Any]]
    generated_at: datetime
