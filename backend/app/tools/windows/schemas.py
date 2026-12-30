"""Pydantic v2 schemas for Windows application catalog, windows, desktop session, and input."""

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

_APP_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,118}[a-z0-9]?$")


class ApplicationCatalogEntry(BaseModel):
    """Normalized discovered or custom-registered Windows application metadata."""

    app_id: str
    display_name: str
    source_type: Literal["builtin", "installed", "shortcut", "custom"]
    category: str = "application"
    executable_available: bool
    is_running: bool = False
    running_pids: list[int] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    description: str | None = None
    executable_path: str | None = None
    executable_name: str | None = None
    enabled: bool = True


class ApplicationCatalogResponse(BaseModel):
    """Public response summarizing discovered/custom applications without exposing full raw paths unless custom/admin."""

    app_id: str
    display_name: str
    source_type: Literal["builtin", "installed", "shortcut", "custom"]
    category: str
    executable_available: bool
    executable_name: str | None = None
    is_running: bool = False
    running_pids: list[int] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    description: str | None = None
    enabled: bool = True


class CustomApplicationCreate(BaseModel):
    """Validated request to register a user-approved custom Windows executable."""

    app_id: str = Field(..., min_length=2, max_length=120)
    display_name: str = Field(..., min_length=1, max_length=200)
    executable_path: str = Field(..., min_length=3, max_length=1024)
    category: str = Field(default="application", min_length=1, max_length=64)
    aliases: list[str] = Field(default_factory=list, max_length=12)
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("app_id")
    @classmethod
    def _normalize_app_id(cls, value: str) -> str:
        normalized = value.strip().lower().replace(" ", "_")
        if not _APP_ID_RE.fullmatch(normalized):
            raise ValueError(
                "app_id must start with alphanumeric characters and use only [a-z0-9._-]."
            )
        return normalized

    @field_validator("display_name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("display_name cannot be blank.")
        return stripped


class ApplicationLaunchResult(BaseModel):
    """Normalized launch outcome without leaking raw environment or internal errors."""

    app_id: str
    display_name: str
    launched: bool
    already_running: bool
    pid: int | None = None
    message: str


class VirtualScreenBounds(BaseModel):
    """Desktop virtual screen bounds in pixels."""

    left: int
    top: int
    width: int
    height: int


class DesktopSessionStatus(BaseModel):
    """Availability of an interactive Windows desktop session for GUI/input actions."""

    platform: str
    is_windows: bool
    desktop_available: bool
    session_locked_or_unavailable: bool = False
    virtual_screen: VirtualScreenBounds | None = None
    message: str
    checked_at: datetime


class WindowBounds(BaseModel):
    """Bounding rectangle of a desktop top-level window."""

    left: int
    top: int
    right: int
    bottom: int
    width: int
    height: int


class WindowInfo(BaseModel):
    """Runtime metadata and safety properties of a visible desktop window."""

    hwnd: int
    title: str
    class_name: str
    pid: int
    process_name: str
    state: Literal["normal", "minimized", "maximized"]
    is_foreground: bool
    is_elevated: bool = False
    is_protected: bool = False
    bounds: WindowBounds | None = None


class CatalogRefreshResponse(BaseModel):
    """Result summary emitted after bounded application catalog discovery."""

    total: int
    builtin_count: int
    installed_count: int
    shortcut_count: int
    custom_count: int
    refreshed_at: datetime
    applications: list[ApplicationCatalogResponse]


class ProcessInspectionSummary(BaseModel):
    """Structured read-only process telemetry entry."""

    pid: int
    name: str
    status: str
    memory_percent: float = 0.0
    cpu_percent: float = 0.0
    is_protected: bool = False
    executable_name: str | None = None


class FilesystemSummaryPayload(BaseModel):
    """Bounded workspace summary returned to the Desktop & Files panel."""

    directory: str
    file_count: int
    directory_count: int
    empty_directory_count: int
    total_bytes: int
    categories: dict[str, int] = Field(default_factory=dict)
    extensions: dict[str, int] = Field(default_factory=dict)
    sample_entries: list[dict[str, Any]] = Field(default_factory=list)
