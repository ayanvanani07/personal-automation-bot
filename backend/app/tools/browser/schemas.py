"""Pydantic v2 contracts for managed Playwright browser sessions, navigation, and artifacts."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

LocatorStrategy = Literal["role", "label", "placeholder", "text", "testid", "css"]


class BrowserSessionCreateRequest(BaseModel):
    """Request payload for creating an isolated managed Chromium browser session."""

    model_config = ConfigDict(extra="forbid")

    session_name: str = Field(default="Managed Chromium Session", min_length=1, max_length=150)
    headless: bool | None = None


class BrowserPageCreateRequest(BaseModel):
    """Request payload for opening a new tab inside an active browser session."""

    model_config = ConfigDict(extra="forbid")

    url: str | None = Field(default=None, max_length=2048)


class BrowserPageInfo(BaseModel):
    """Sanitized summary of a managed browser tab/page (no cookies or storage tokens)."""

    page_id: str
    url: str
    title: str
    is_active: bool
    is_loading: bool = False
    created_at: datetime


class BrowserSessionResponse(BaseModel):
    """Serialized managed browser session metadata."""

    session_id: UUID
    session_name: str
    browser_type: Literal["chromium"] = "chromium"
    headless: bool
    status: Literal["creating", "active", "disconnected", "closed", "failed"]
    active_page_id: str | None = None
    page_count: int = 0
    pages: list[BrowserPageInfo] = Field(default_factory=list)
    created_at: datetime
    last_activity_at: datetime
    closed_at: datetime | None = None


class BrowserLocatorSpec(BaseModel):
    """Controlled backend-validated locator definition (no arbitrary JS eval)."""

    strategy: LocatorStrategy
    value: str = Field(..., min_length=1, max_length=256)
    name: str | None = Field(default=None, max_length=200)
    exact: bool = False


class BrowserPageContentResponse(BaseModel):
    """Bounded, prompt-injection-neutralized webpage content inspection payload."""

    session_id: UUID
    page_id: str
    url: str
    title: str
    is_loading: bool = False
    untrusted_source: Literal[True] = True
    prompt_injection_boundary: str = "untrusted_web_content"
    visible_text: str = ""
    headings: list[dict[str, str]] = Field(default_factory=list)
    links: list[dict[str, str]] = Field(default_factory=list)
    buttons: list[dict[str, Any]] = Field(default_factory=list)
    forms: list[dict[str, Any]] = Field(default_factory=list)
    truncated: bool = False


class BrowserArtifactItem(BaseModel):
    """Metadata for controlled screenshots or downloads stored under storage/browser/."""

    kind: Literal["screenshots", "downloads"]
    filename: str
    extension: str
    size_bytes: int
    created_at: datetime
    artifact_url: str


class BrowserArtifactListResponse(BaseModel):
    """Listing of safely stored browser screenshot and download artifacts."""

    screenshots: list[BrowserArtifactItem] = Field(default_factory=list)
    downloads: list[BrowserArtifactItem] = Field(default_factory=list)
