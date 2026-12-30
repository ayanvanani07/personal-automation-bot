"""Pydantic v2 contracts for integration connections, OAuth, health, and provider APIs."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import (
    IntegrationConnectionStatus,
    IntegrationProvider,
    IntegrationSyncStatus,
)


class IntegrationSyncStateResponse(BaseModel):
    """Public synchronization state for one external resource stream."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    connection_id: UUID
    resource_type: str
    sync_cursor: str | None = None
    last_synced_at: datetime | None = None
    sync_status: IntegrationSyncStatus
    error_information: str | None = None
    created_at: datetime
    updated_at: datetime


class IntegrationConnectionResponse(BaseModel):
    """Public metadata for a connected account (strictly excludes tokens/secrets)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    provider: IntegrationProvider
    account_identifier: str
    display_name: str | None = None
    connection_status: IntegrationConnectionStatus
    credential_ref: str | None = None
    granted_scopes: list[str] = Field(default_factory=list)
    connected_at: datetime | None = None
    last_synced_at: datetime | None = None
    last_health_check_at: datetime | None = None
    last_error: str | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    sync_states: list[IntegrationSyncStateResponse] = Field(default_factory=list)


class IntegrationProviderSummary(BaseModel):
    """Catalog summary for a supported external service provider."""

    provider: IntegrationProvider
    display_name: str
    description: str
    oauth_configured: bool
    default_scopes: list[str] = Field(default_factory=list)
    allowed_scopes: list[str] = Field(default_factory=list)
    available_tools: list[str] = Field(default_factory=list)
    connection_count: int = 0
    connected_count: int = 0
    connections: list[IntegrationConnectionResponse] = Field(default_factory=list)


class IntegrationOverviewResponse(BaseModel):
    """Top-level response listing all supported providers and connected accounts."""

    providers: list[IntegrationProviderSummary]
    total_connections: int
    connected_accounts: int


class IntegrationHealthResponse(BaseModel):
    """Health diagnostic result for one integration provider or account."""

    provider: IntegrationProvider
    connection_id: UUID | None = None
    healthy: bool
    status: IntegrationConnectionStatus
    checked_at: datetime
    latency_ms: float | None = None
    message: str
    rate_limit_remaining: int | None = None


class OAuthStartRequest(BaseModel):
    """Initiate an OAuth 2.0 authorization request with explicit least-privilege scopes."""

    model_config = ConfigDict(extra="forbid")

    scopes: list[str] | None = None
    redirect_uri: str | None = Field(default=None, max_length=500)
    origin: str | None = Field(default=None, max_length=255)


class OAuthStartResponse(BaseModel):
    """Authorization URL and single-use CSRF state returned to initiate login."""

    provider: IntegrationProvider
    authorization_url: str
    state: str
    scopes: list[str]
    redirect_uri: str
    expires_at: datetime


class OAuthCallbackRequest(BaseModel):
    """Exchange OAuth authorization code with state and callback origin verification."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., min_length=1, max_length=2048)
    state: str = Field(..., min_length=8, max_length=256)
    origin: str | None = Field(default=None, max_length=255)


class IntegrationDisconnectResponse(BaseModel):
    """Outcome of disconnecting and/or revoking an external account."""

    disconnected: bool
    revoked_upstream: bool
    connection_id: UUID
    provider: IntegrationProvider
    account_identifier: str


class GmailAttachmentMetadata(BaseModel):
    """Non-binary metadata descriptor for email attachments."""

    attachment_id: str | None = None
    filename: str
    mime_type: str
    size_bytes: int = 0


class GmailMessageSummary(BaseModel):
    """Bounded sanitized Gmail message summary marked as untrusted external content."""

    id: str
    thread_id: str
    label_ids: list[str] = Field(default_factory=list)
    subject: str = ""
    sender: str = ""
    snippet: str = ""
    date_header: str | None = None
    is_unread: bool = False
    is_starred: bool = False
    untrusted_source: bool = True


class GmailMessageDetail(GmailMessageSummary):
    """Sanitized full Gmail message detail with decoded text/html and attachment metadata."""

    recipients: list[str] = Field(default_factory=list)
    cc: list[str] = Field(default_factory=list)
    body_text: str = ""
    body_html: str | None = None
    attachments: list[GmailAttachmentMetadata] = Field(default_factory=list)
    prompt_injection_boundary: str = "untrusted_external_email_content"


class GmailCreateDraftRequest(BaseModel):
    """Create a Gmail draft without sending (explicit user confirmation handles sending)."""

    model_config = ConfigDict(extra="forbid")

    connection_id: UUID | None = None
    to: list[str] = Field(..., min_length=1, max_length=20)
    cc: list[str] = Field(default_factory=list, max_length=20)
    bcc: list[str] = Field(default_factory=list, max_length=20)
    subject: str = Field(..., min_length=1, max_length=500)
    body_text: str = Field(..., min_length=1, max_length=50_000)
    body_html: str | None = Field(default=None, max_length=100_000)
    thread_id: str | None = Field(default=None, max_length=128)


class GmailSendMessageRequest(GmailCreateDraftRequest):
    """Send an email via Gmail (requires HIGH-risk approval via PermissionManager)."""

    in_reply_to: str | None = Field(default=None, max_length=256)
    idempotency_key: str | None = Field(default=None, max_length=128)
    approval_id: UUID | None = None


class GmailMessageActionRequest(BaseModel):
    """Non-destructive or trash Gmail label/state mutations."""

    model_config = ConfigDict(extra="forbid")

    connection_id: UUID | None = None
    add_labels: list[str] = Field(default_factory=list, max_length=20)
    remove_labels: list[str] = Field(default_factory=list, max_length=20)


class CalendarListItem(BaseModel):
    """Minimal Google Calendar metadata."""

    id: str
    summary: str
    time_zone: str = "UTC"
    primary: bool = False
    access_role: str | None = None


class CalendarEventItem(BaseModel):
    """Sanitized Google Calendar event summary/detail."""

    id: str
    calendar_id: str = "primary"
    summary: str = ""
    description: str = ""
    location: str = ""
    status: str = "confirmed"
    start_time: str
    end_time: str
    timezone: str | None = None
    attendees: list[str] = Field(default_factory=list)
    recurrence: list[str] = Field(default_factory=list)
    html_link: str | None = None
    untrusted_source: bool = True
    prompt_injection_boundary: str = "untrusted_external_calendar_content"


class CalendarCreateEventRequest(BaseModel):
    """Create a Google Calendar event (HIGH-risk approval required)."""

    model_config = ConfigDict(extra="forbid")

    connection_id: UUID | None = None
    calendar_id: str = Field(default="primary", min_length=1, max_length=256)
    summary: str = Field(..., min_length=1, max_length=500)
    description: str | None = Field(default=None, max_length=10_000)
    location: str | None = Field(default=None, max_length=500)
    start_time: datetime
    end_time: datetime
    timezone: str = Field(default="UTC", min_length=1, max_length=100)
    attendees: list[str] = Field(default_factory=list, max_length=50)
    recurrence: list[str] = Field(default_factory=list, max_length=10)
    reminder_minutes: int | None = Field(default=None, ge=0, le=40320)
    check_conflicts: bool = True
    idempotency_key: str | None = Field(default=None, max_length=128)
    approval_id: UUID | None = None

    @field_validator("end_time")
    @classmethod
    def _validate_end_after_start(cls, end_time: datetime, info: Any) -> datetime:
        start_time = info.data.get("start_time")
        if isinstance(start_time, datetime) and end_time <= start_time:
            raise ValueError("Calendar event end_time must be strictly later than start_time.")
        return end_time


class CalendarUpdateEventRequest(BaseModel):
    """Update an existing Google Calendar event (HIGH-risk approval required)."""

    model_config = ConfigDict(extra="forbid")

    connection_id: UUID | None = None
    calendar_id: str = Field(default="primary", min_length=1, max_length=256)
    summary: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = Field(default=None, max_length=10_000)
    location: str | None = Field(default=None, max_length=500)
    start_time: datetime | None = None
    end_time: datetime | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=100)
    attendees: list[str] | None = None
    recurrence: list[str] | None = None
    status: str | None = Field(default=None, max_length=32)
    approval_id: UUID | None = None


class CalendarFreeSlotItem(BaseModel):
    """Free availability window computed between busy intervals."""

    start_time: str
    end_time: str
    duration_minutes: int


class GitHubRepositoryItem(BaseModel):
    """Sanitized GitHub repository summary/detail."""

    id: int
    name: str
    full_name: str
    private: bool
    description: str = ""
    default_branch: str = "main"
    html_url: str
    open_issues_count: int = 0
    stargazers_count: int = 0
    updated_at: str | None = None
    untrusted_source: bool = True


class GitHubIssueItem(BaseModel):
    """Sanitized GitHub issue record marked as untrusted external content."""

    number: int
    title: str
    state: str
    body: str = ""
    author: str = ""
    labels: list[str] = Field(default_factory=list)
    assignees: list[str] = Field(default_factory=list)
    html_url: str
    created_at: str | None = None
    updated_at: str | None = None
    untrusted_source: bool = True
    prompt_injection_boundary: str = "untrusted_external_github_content"


class GitHubCreateIssueRequest(BaseModel):
    """Create a GitHub issue (requires confirmation/approval)."""

    model_config = ConfigDict(extra="forbid")

    connection_id: UUID | None = None
    repository: str = Field(..., min_length=3, max_length=200)
    title: str = Field(..., min_length=1, max_length=500)
    body: str | None = Field(default=None, max_length=65_000)
    labels: list[str] = Field(default_factory=list, max_length=20)
    assignees: list[str] = Field(default_factory=list, max_length=10)
    idempotency_key: str | None = Field(default=None, max_length=128)
    approval_id: UUID | None = None


class GitHubUpdateIssueRequest(BaseModel):
    """Update a GitHub issue (requires confirmation/approval)."""

    model_config = ConfigDict(extra="forbid")

    connection_id: UUID | None = None
    repository: str = Field(..., min_length=3, max_length=200)
    title: str | None = Field(default=None, min_length=1, max_length=500)
    body: str | None = Field(default=None, max_length=65_000)
    state: str | None = Field(default=None, pattern="^(open|closed)$")
    labels: list[str] | None = None
    assignees: list[str] | None = None
    approval_id: UUID | None = None


class GitHubCommentRequest(BaseModel):
    """Post a GitHub issue/PR comment (requires confirmation/approval)."""

    model_config = ConfigDict(extra="forbid")

    connection_id: UUID | None = None
    repository: str = Field(..., min_length=3, max_length=200)
    body: str = Field(..., min_length=1, max_length=65_000)
    idempotency_key: str | None = Field(default=None, max_length=128)
    approval_id: UUID | None = None


class GitHubPullRequestItem(BaseModel):
    """Sanitized GitHub pull request summary/detail."""

    number: int
    title: str
    state: str
    body: str = ""
    author: str = ""
    draft: bool = False
    head_ref: str = ""
    base_ref: str = ""
    mergeable_state: str | None = None
    changed_files_count: int | None = None
    changed_files: list[dict[str, Any]] = Field(default_factory=list)
    html_url: str
    untrusted_source: bool = True
    prompt_injection_boundary: str = "untrusted_external_github_content"
