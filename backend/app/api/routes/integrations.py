"""Phase 10 External Integration management, OAuth, Gmail, Google Calendar, and GitHub routes."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_app_settings,
    get_db_session,
    get_integration_manager,
    get_integration_service,
    get_permission_manager,
    get_tool_registry,
)
from app.core.config import Settings
from app.core.constants import IntegrationProvider, LogLevel
from app.core.exceptions import AppException
from app.integrations import IntegrationManager, IntegrationService
from app.integrations.github.service import GitHubService
from app.integrations.gmail.service import GmailService
from app.integrations.google_calendar.service import GoogleCalendarService
from app.integrations.schemas import (
    CalendarCreateEventRequest,
    CalendarUpdateEventRequest,
    GitHubCommentRequest,
    GitHubCreateIssueRequest,
    GitHubUpdateIssueRequest,
    GmailCreateDraftRequest,
    GmailSendMessageRequest,
    IntegrationConnectionResponse,
    IntegrationDisconnectResponse,
    IntegrationHealthResponse,
    IntegrationOverviewResponse,
    IntegrationProviderSummary,
    OAuthCallbackRequest,
    OAuthStartRequest,
    OAuthStartResponse,
)
from app.security.audit_manager import AuditManager
from app.security.permission_manager import PermissionManager
from app.tools.base.tool_context import ToolContext
from app.tools.registry import ToolRegistry

router = APIRouter()
_audit = AuditManager()


def _execute_authorized_integration_tool(
    *,
    db: Session,
    settings: Settings,
    registry: ToolRegistry,
    permission_manager: PermissionManager,
    tool_name: str,
    raw_parameters: dict[str, Any],
    approval_id: UUID | None,
) -> dict[str, Any]:
    """Route external mutating actions strictly through PermissionManager -> ToolRegistry.execute_authorized."""
    tool = registry.get(tool_name)
    record = registry.get_record(db, tool_name)
    validated_params = tool.validate_parameters(raw_parameters)
    allowed_roots = settings.resolved_allowed_filesystem_roots
    context = ToolContext(
        allowed_roots=allowed_roots,
        approval_id=approval_id,
        dry_run=False,
    )
    target = tool.resolve_target(validated_params, context)
    check = permission_manager.authorize_tool_execution(
        db=db,
        tool_name=tool_name,
        tool_enabled=record.enabled,
        category=tool.definition.category,
        default_risk=tool.definition.default_risk,
        parameters=validated_params,
        target=target,
        allowed_roots=allowed_roots,
        approval_id=approval_id,
        dry_run=False,
    )
    if not check.allowed or check.authorization is None:
        code = "APPROVAL_REQUIRED" if check.requires_approval else "POLICY_DENIED"
        _audit.record(
            db,
            level=LogLevel.WARNING,
            event_type=f"integration.{code.lower()}",
            message=f"Blocked direct integration write '{tool_name}': {check.evaluation.reason}",
            metadata={"tool_name": tool_name, "target": target, "risk_level": check.evaluation.risk.level.value},
        )
        raise AppException(
            check.evaluation.reason,
            error_code=code,
            status_code=status.HTTP_403_FORBIDDEN,
            details={
                "tool_name": tool_name,
                "target": target,
                "risk_level": check.evaluation.risk.level.value,
                "requires_approval": check.requires_approval,
            },
        )

    result = registry.execute_authorized(tool, check.authorization, context)
    _audit.record(
        db,
        level=LogLevel.INFO if result.success else LogLevel.WARNING,
        event_type=f"integration.{tool_name}",
        message=result.message,
        metadata={"tool_name": tool_name, "success": result.success, "target": target},
    )
    if not result.success:
        raise AppException(
            result.message,
            error_code=result.error or "INTEGRATION_EXECUTION_FAILED",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return dict(result.data) if isinstance(result.data, dict) else {"result": result.data}


# ---------------------------------------------------------------------------
# Integration overview & connections
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=IntegrationOverviewResponse,
    summary="List available external integrations and connected accounts",
)
def list_integrations_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[IntegrationService, Depends(get_integration_service)],
) -> IntegrationOverviewResponse:
    """List Gmail, Google Calendar, and GitHub connection summaries without exposing secrets."""
    return service.list_overview(db)


@router.get(
    "/connections/{connection_id}",
    response_model=IntegrationConnectionResponse,
    summary="Get metadata for one connected integration account",
)
def get_connection_endpoint(
    connection_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[IntegrationService, Depends(get_integration_service)],
) -> IntegrationConnectionResponse:
    """Return account connection details and sync states (excluding encrypted vault credentials)."""
    row = service.get_connection(db, connection_id)
    return IntegrationConnectionResponse.model_validate(row)


# ---------------------------------------------------------------------------
# OAuth 2.0 Authorization Lifecycle
# ---------------------------------------------------------------------------


@router.get(
    "/oauth/{provider}/authorize",
    response_model=OAuthStartResponse,
    summary="Generate an OAuth 2.0 authorization URL with CSRF state",
)
def get_oauth_authorization_url_endpoint(
    provider: IntegrationProvider,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    redirect_uri: Annotated[str | None, Query(max_length=500)] = None,
    origin: Annotated[str | None, Query(max_length=255)] = None,
) -> OAuthStartResponse:
    """Generate a least-privilege OAuth authorization URL and single-use CSRF state token."""
    return manager.oauth.start_oauth(
        provider,
        redirect_uri_override=redirect_uri,
        origin=origin,
        db=db,
    )


@router.post(
    "/oauth/{provider}/start",
    response_model=OAuthStartResponse,
    summary="Start OAuth authorization flow with optional custom least-privilege scopes",
)
def start_oauth_flow_endpoint(
    provider: IntegrationProvider,
    payload: OAuthStartRequest,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
) -> OAuthStartResponse:
    """Start OAuth authorization and issue single-use PKCE + CSRF state metadata."""
    return manager.oauth.start_oauth(
        provider,
        requested_scopes=payload.scopes,
        redirect_uri_override=payload.redirect_uri,
        origin=payload.origin,
        db=db,
    )


@router.post(
    "/oauth/{provider}/callback",
    response_model=IntegrationConnectionResponse,
    summary="Exchange OAuth authorization code and store encrypted tokens in vault",
)
def post_oauth_callback_endpoint(
    provider: IntegrationProvider,
    payload: OAuthCallbackRequest,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
) -> IntegrationConnectionResponse:
    """Complete OAuth authorization cleanly and return public connection metadata."""
    conn = manager.oauth.complete_callback(
        db,
        provider=provider,
        code=payload.code,
        state=payload.state,
        origin=payload.origin,
    )
    return IntegrationConnectionResponse.model_validate(conn)


@router.get(
    "/oauth/{provider}/callback",
    response_model=IntegrationConnectionResponse,
    summary="Handle standard HTTP GET OAuth redirect callback",
)
def get_oauth_callback_endpoint(
    provider: IntegrationProvider,
    code: Annotated[str, Query(min_length=1, max_length=2048)],
    state: Annotated[str, Query(min_length=8, max_length=256)],
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
) -> IntegrationConnectionResponse:
    """Handle standard browser redirect callback and persist encrypted tokens safely."""
    conn = manager.oauth.complete_callback(db, provider=provider, code=code, state=state)
    return IntegrationConnectionResponse.model_validate(conn)


@router.post(
    "/oauth/{provider}/revoke/{connection_id}",
    response_model=IntegrationDisconnectResponse,
    summary="Revoke OAuth tokens upstream and delete local encrypted credentials",
)
def revoke_oauth_endpoint(
    provider: IntegrationProvider,
    connection_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[IntegrationService, Depends(get_integration_service)],
) -> IntegrationDisconnectResponse:
    """Revoke and disconnect a specific connected account."""
    return service.disconnect_connection(db, provider=provider, connection_id=connection_id)


# ---------------------------------------------------------------------------
# Gmail Endpoints
# ---------------------------------------------------------------------------


@router.get("/gmail/messages", summary="List Gmail messages")
def gmail_list_messages_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    connection_id: Annotated[UUID | None, Query()] = None,
    unread_only: Annotated[bool, Query()] = False,
    max_results: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict[str, Any]:
    return GmailService(manager).list_messages(
        db,
        connection_id=connection_id,
        unread_only=unread_only,
        max_results=max_results,
    )


@router.get("/gmail/messages/search", summary="Search Gmail messages")
def gmail_search_messages_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    q: Annotated[str, Query(min_length=1, max_length=500)],
    connection_id: Annotated[UUID | None, Query()] = None,
    max_results: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict[str, Any]:
    return GmailService(manager).list_messages(
        db,
        connection_id=connection_id,
        query=q,
        max_results=max_results,
    )


@router.get("/gmail/messages/{message_id}", summary="Get sanitized Gmail message details")
def gmail_get_message_endpoint(
    message_id: str,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    connection_id: Annotated[UUID | None, Query()] = None,
) -> dict[str, Any]:
    return GmailService(manager).get_message(db, message_id, connection_id=connection_id)


@router.get("/gmail/threads/{thread_id}", summary="Get sanitized Gmail message thread")
def gmail_get_thread_endpoint(
    thread_id: str,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    connection_id: Annotated[UUID | None, Query()] = None,
) -> dict[str, Any]:
    return GmailService(manager).get_thread(db, thread_id, connection_id=connection_id)


@router.get("/gmail/labels", summary="List Gmail labels")
def gmail_list_labels_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    connection_id: Annotated[UUID | None, Query()] = None,
) -> dict[str, Any]:
    return GmailService(manager).list_labels(db, connection_id=connection_id)


@router.post("/gmail/drafts", status_code=status.HTTP_201_CREATED, summary="Create a Gmail draft")
def gmail_create_draft_endpoint(
    payload: GmailCreateDraftRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    permissions: Annotated[PermissionManager, Depends(get_permission_manager)],
) -> dict[str, Any]:
    return _execute_authorized_integration_tool(
        db=db,
        settings=settings,
        registry=registry,
        permission_manager=permissions,
        tool_name="gmail_create_draft",
        raw_parameters=payload.model_dump(mode="json"),
        approval_id=None,
    )


@router.post("/gmail/messages/send", summary="Send a Gmail message (requires single-use approval)")
def gmail_send_message_endpoint(
    payload: GmailSendMessageRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    permissions: Annotated[PermissionManager, Depends(get_permission_manager)],
) -> dict[str, Any]:
    return _execute_authorized_integration_tool(
        db=db,
        settings=settings,
        registry=registry,
        permission_manager=permissions,
        tool_name="gmail_send_message",
        raw_parameters=payload.model_dump(mode="json", exclude={"approval_id"}),
        approval_id=payload.approval_id,
    )


# ---------------------------------------------------------------------------
# Google Calendar Endpoints
# ---------------------------------------------------------------------------


@router.get("/google_calendar/calendars", summary="List accessible Google Calendars")
def calendar_list_calendars_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    connection_id: Annotated[UUID | None, Query()] = None,
) -> dict[str, Any]:
    return GoogleCalendarService(manager).list_calendars(db, connection_id=connection_id)


@router.get("/google_calendar/events", summary="List Google Calendar events")
def calendar_list_events_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    connection_id: Annotated[UUID | None, Query()] = None,
    calendar_id: Annotated[str, Query(max_length=256)] = "primary",
    time_min: Annotated[datetime | None, Query()] = None,
    time_max: Annotated[datetime | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    max_results: Annotated[int, Query(ge=1, le=50)] = 25,
) -> dict[str, Any]:
    return GoogleCalendarService(manager).list_events(
        db,
        connection_id=connection_id,
        calendar_id=calendar_id,
        time_min=time_min,
        time_max=time_max,
        query=q,
        max_results=max_results,
    )


@router.get("/google_calendar/free-time", summary="Find free time slots in Google Calendar")
def calendar_free_time_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    time_min: Annotated[datetime, Query()],
    time_max: Annotated[datetime, Query()],
    duration_minutes: Annotated[int, Query(ge=5, le=1440)] = 30,
    calendar_id: Annotated[str, Query(max_length=256)] = "primary",
    timezone: Annotated[str, Query(max_length=100)] = "UTC",
    connection_id: Annotated[UUID | None, Query()] = None,
) -> dict[str, Any]:
    return GoogleCalendarService(manager).find_free_time(
        db,
        time_min=time_min,
        time_max=time_max,
        duration_minutes=duration_minutes,
        calendar_id=calendar_id,
        timezone_name=timezone,
        connection_id=connection_id,
    )


@router.get("/google_calendar/events/{event_id}", summary="Get Google Calendar event details")
def calendar_get_event_endpoint(
    event_id: str,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    calendar_id: Annotated[str, Query(max_length=256)] = "primary",
    connection_id: Annotated[UUID | None, Query()] = None,
) -> dict[str, Any]:
    return GoogleCalendarService(manager).get_event(
        db,
        event_id,
        calendar_id=calendar_id,
        connection_id=connection_id,
    )


@router.post(
    "/google_calendar/events",
    status_code=status.HTTP_201_CREATED,
    summary="Create a Google Calendar event (requires approval)",
)
def calendar_create_event_endpoint(
    payload: CalendarCreateEventRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    permissions: Annotated[PermissionManager, Depends(get_permission_manager)],
) -> dict[str, Any]:
    return _execute_authorized_integration_tool(
        db=db,
        settings=settings,
        registry=registry,
        permission_manager=permissions,
        tool_name="calendar_create_event",
        raw_parameters=payload.model_dump(mode="json", exclude={"approval_id"}),
        approval_id=payload.approval_id,
    )


@router.patch(
    "/google_calendar/events/{event_id}",
    summary="Update a Google Calendar event (requires approval)",
)
def calendar_update_event_endpoint(
    event_id: str,
    payload: CalendarUpdateEventRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    permissions: Annotated[PermissionManager, Depends(get_permission_manager)],
) -> dict[str, Any]:
    params = payload.model_dump(mode="json", exclude={"approval_id"})
    params["event_id"] = event_id
    return _execute_authorized_integration_tool(
        db=db,
        settings=settings,
        registry=registry,
        permission_manager=permissions,
        tool_name="calendar_update_event",
        raw_parameters=params,
        approval_id=payload.approval_id,
    )


@router.delete(
    "/google_calendar/events/{event_id}",
    summary="Delete a Google Calendar event (requires approval)",
)
def calendar_delete_event_endpoint(
    event_id: str,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    permissions: Annotated[PermissionManager, Depends(get_permission_manager)],
    calendar_id: Annotated[str, Query(max_length=256)] = "primary",
    connection_id: Annotated[UUID | None, Query()] = None,
    approval_id: Annotated[UUID | None, Query()] = None,
) -> dict[str, Any]:
    return _execute_authorized_integration_tool(
        db=db,
        settings=settings,
        registry=registry,
        permission_manager=permissions,
        tool_name="calendar_delete_event",
        raw_parameters={
            "event_id": event_id,
            "calendar_id": calendar_id,
            "connection_id": str(connection_id) if connection_id else None,
        },
        approval_id=approval_id,
    )


# ---------------------------------------------------------------------------
# GitHub Endpoints
# ---------------------------------------------------------------------------


@router.get("/github/repositories", summary="List or search GitHub repositories")
def github_list_repositories_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    connection_id: Annotated[UUID | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    per_page: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict[str, Any]:
    return GitHubService(manager).list_repositories(
        db,
        connection_id=connection_id,
        query=q,
        per_page=per_page,
    )


@router.get("/github/repositories/{owner}/{repo}", summary="Get GitHub repository details")
def github_get_repository_endpoint(
    owner: str,
    repo: str,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    connection_id: Annotated[UUID | None, Query()] = None,
) -> dict[str, Any]:
    return GitHubService(manager).get_repository(
        db, f"{owner}/{repo}", connection_id=connection_id
    )


@router.get("/github/repositories/{owner}/{repo}/issues", summary="List GitHub repository issues")
def github_list_issues_endpoint(
    owner: str,
    repo: str,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    state: Annotated[str, Query(pattern="^(open|closed|all)$")] = "open",
    per_page: Annotated[int, Query(ge=1, le=50)] = 25,
    connection_id: Annotated[UUID | None, Query()] = None,
) -> dict[str, Any]:
    return GitHubService(manager).list_issues(
        db,
        f"{owner}/{repo}",
        state=state,
        per_page=per_page,
        connection_id=connection_id,
    )


@router.post(
    "/github/repositories/{owner}/{repo}/issues",
    status_code=status.HTTP_201_CREATED,
    summary="Create a GitHub repository issue (requires confirmation/approval)",
)
def github_create_issue_endpoint(
    owner: str,
    repo: str,
    payload: GitHubCreateIssueRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    permissions: Annotated[PermissionManager, Depends(get_permission_manager)],
) -> dict[str, Any]:
    params = payload.model_dump(mode="json", exclude={"approval_id"})
    params["repository"] = f"{owner}/{repo}"
    return _execute_authorized_integration_tool(
        db=db,
        settings=settings,
        registry=registry,
        permission_manager=permissions,
        tool_name="github_create_issue",
        raw_parameters=params,
        approval_id=payload.approval_id,
    )


@router.patch(
    "/github/repositories/{owner}/{repo}/issues/{issue_number}",
    summary="Update a GitHub issue (requires confirmation/approval)",
)
def github_update_issue_endpoint(
    owner: str,
    repo: str,
    issue_number: int,
    payload: GitHubUpdateIssueRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    permissions: Annotated[PermissionManager, Depends(get_permission_manager)],
) -> dict[str, Any]:
    params = payload.model_dump(mode="json", exclude={"approval_id"})
    params["repository"] = f"{owner}/{repo}"
    params["issue_number"] = issue_number
    return _execute_authorized_integration_tool(
        db=db,
        settings=settings,
        registry=registry,
        permission_manager=permissions,
        tool_name="github_update_issue",
        raw_parameters=params,
        approval_id=payload.approval_id,
    )


@router.post(
    "/github/repositories/{owner}/{repo}/issues/{issue_number}/comments",
    status_code=status.HTTP_201_CREATED,
    summary="Comment on a GitHub issue (requires confirmation/approval)",
)
def github_add_issue_comment_endpoint(
    owner: str,
    repo: str,
    issue_number: int,
    payload: GitHubCommentRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    permissions: Annotated[PermissionManager, Depends(get_permission_manager)],
) -> dict[str, Any]:
    params = payload.model_dump(mode="json", exclude={"approval_id"})
    params["repository"] = f"{owner}/{repo}"
    params["issue_number"] = issue_number
    return _execute_authorized_integration_tool(
        db=db,
        settings=settings,
        registry=registry,
        permission_manager=permissions,
        tool_name="github_add_issue_comment",
        raw_parameters=params,
        approval_id=payload.approval_id,
    )


@router.get("/github/repositories/{owner}/{repo}/pulls", summary="List GitHub pull requests")
def github_list_pulls_endpoint(
    owner: str,
    repo: str,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    state: Annotated[str, Query(pattern="^(open|closed|all)$")] = "open",
    per_page: Annotated[int, Query(ge=1, le=50)] = 25,
    connection_id: Annotated[UUID | None, Query()] = None,
) -> dict[str, Any]:
    return GitHubService(manager).list_pull_requests(
        db,
        f"{owner}/{repo}",
        state=state,
        per_page=per_page,
        connection_id=connection_id,
    )


@router.get(
    "/github/repositories/{owner}/{repo}/pulls/{pr_number}",
    summary="Get GitHub pull request details and changed files",
)
def github_get_pull_endpoint(
    owner: str,
    repo: str,
    pr_number: int,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[IntegrationManager, Depends(get_integration_manager)],
    include_files: Annotated[bool, Query()] = True,
    connection_id: Annotated[UUID | None, Query()] = None,
) -> dict[str, Any]:
    return GitHubService(manager).get_pull_request(
        db,
        f"{owner}/{repo}",
        pr_number,
        include_files=include_files,
        connection_id=connection_id,
    )


# ---------------------------------------------------------------------------
# Provider-Parameterized Management Routes (declared LAST after static routes)
# ---------------------------------------------------------------------------


@router.get(
    "/{provider}",
    response_model=IntegrationProviderSummary,
    summary="Get integration details and connected accounts for one provider",
)
def get_provider_details_endpoint(
    provider: IntegrationProvider,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[IntegrationService, Depends(get_integration_service)],
) -> IntegrationProviderSummary:
    return service.get_provider_details(db, provider)


@router.get(
    "/{provider}/status",
    response_model=list[IntegrationConnectionResponse],
    summary="Get connection statuses for one integration provider",
)
def get_provider_status_endpoint(
    provider: IntegrationProvider,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[IntegrationService, Depends(get_integration_service)],
) -> list[IntegrationConnectionResponse]:
    summary = service.get_provider_details(db, provider)
    return summary.connections


@router.get(
    "/{provider}/health",
    response_model=list[IntegrationHealthResponse],
    summary="Check live integration health for connected provider accounts",
)
def get_provider_health_endpoint(
    provider: IntegrationProvider,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[IntegrationService, Depends(get_integration_service)],
    connection_id: Annotated[UUID | None, Query()] = None,
) -> list[IntegrationHealthResponse]:
    return service.check_provider_health(db, provider, connection_id=connection_id)


@router.delete(
    "/{provider}/connections/{connection_id}",
    response_model=IntegrationDisconnectResponse,
    summary="Disconnect and revoke credentials for a connected integration account",
)
def disconnect_integration_endpoint(
    provider: IntegrationProvider,
    connection_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[IntegrationService, Depends(get_integration_service)],
) -> IntegrationDisconnectResponse:
    return service.disconnect_connection(db, provider=provider, connection_id=connection_id)


@router.post(
    "/{provider}/reconnect",
    response_model=OAuthStartResponse,
    summary="Generate an OAuth authorization URL to reconnect a provider account",
)
def reconnect_integration_endpoint(
    provider: IntegrationProvider,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[IntegrationService, Depends(get_integration_service)],
    connection_id: Annotated[UUID | None, Query()] = None,
    payload: OAuthStartRequest | None = None,
) -> OAuthStartResponse:
    return service.start_reconnect(
        db,
        provider=provider,
        connection_id=connection_id,
        payload=payload,
    )
