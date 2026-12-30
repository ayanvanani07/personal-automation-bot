"""Read-only Windows inspection, application catalog management, and workspace file summary routes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_app_settings, get_db_session, get_event_manager
from app.core.config import Settings
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.tools.base.tool_context import ToolContext
from app.tools.filesystem.filesystem_inspector import FilesystemInspectorTool
from app.tools.windows.application_catalog import ApplicationCatalogService
from app.tools.windows.desktop_session import DesktopSessionService
from app.tools.windows.exceptions import WindowsAutomationError
from app.tools.windows.schemas import (
    ApplicationCatalogResponse,
    CatalogRefreshResponse,
    CustomApplicationCreate,
    DesktopSessionStatus,
    FilesystemSummaryPayload,
    WindowInfo,
)
from app.tools.windows.window_inspector import WindowInspectorService

router = APIRouter()
_catalog_service = ApplicationCatalogService()
_desktop_session_service = DesktopSessionService()
_window_inspector_service = WindowInspectorService()
_filesystem_inspector_tool = FilesystemInspectorTool()


@router.get(
    "/session",
    response_model=DesktopSessionStatus,
    summary="Inspect Windows interactive desktop session availability",
)
def get_desktop_session_status() -> DesktopSessionStatus:
    """Return Windows platform compatibility, interactive desktop session, and virtual bounds."""
    return _desktop_session_service.inspect_session()


@router.get(
    "/applications",
    response_model=CatalogRefreshResponse,
    summary="List discovered and custom Windows applications",
)
def list_windows_applications(
    db: Annotated[Session, Depends(get_db_session)],
    refresh: Annotated[bool, Query()] = False,
) -> CatalogRefreshResponse:
    """List curated, discovered, and user-registered Windows applications with running status."""
    return _catalog_service.build_refresh_response(db, refresh=refresh)


@router.post(
    "/applications/refresh",
    response_model=CatalogRefreshResponse,
    summary="Refresh bounded Windows application catalog discovery",
)
def refresh_windows_applications(
    db: Annotated[Session, Depends(get_db_session)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> CatalogRefreshResponse:
    """Scan bounded Windows App Paths and Start Menu shortcuts without modifying the OS."""
    summary = _catalog_service.build_refresh_response(db, refresh=True)
    event_manager.publish_sync(
        EventType.WINDOWS_APPLICATION_DISCOVERED,
        {"total": summary.total, "custom_count": summary.custom_count},
    )
    return summary


@router.post(
    "/applications/custom",
    response_model=ApplicationCatalogResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a user-approved custom Windows executable",
)
def register_custom_application(
    payload: CustomApplicationCreate,
    db: Annotated[Session, Depends(get_db_session)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> ApplicationCatalogResponse:
    """Validate executable extension/security policy and register a custom app definition."""
    entry = _catalog_service.register_custom_application(db, payload)
    event_manager.publish_sync(
        EventType.WINDOWS_APPLICATION_DISCOVERED,
        {"app_id": entry.app_id, "source_type": entry.source_type},
    )
    return ApplicationCatalogResponse(
        app_id=entry.app_id,
        display_name=entry.display_name,
        source_type=entry.source_type,
        category=entry.category,
        executable_available=entry.executable_available,
        executable_name=entry.executable_name,
        is_running=entry.is_running,
        running_pids=entry.running_pids,
        aliases=entry.aliases,
        description=entry.description,
        enabled=entry.enabled,
    )


@router.delete(
    "/applications/custom/{app_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a user-registered custom application",
)
def remove_custom_application(
    app_id: str,
    db: Annotated[Session, Depends(get_db_session)],
) -> None:
    """Delete a custom application definition cleanly."""
    _catalog_service.delete_custom_application(db, app_id)


@router.get(
    "/windows",
    response_model=list[WindowInfo],
    summary="List visible Windows desktop application windows",
)
def list_visible_windows(
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
    title_contains: Annotated[str | None, Query()] = None,
    process_name: Annotated[str | None, Query()] = None,
) -> list[WindowInfo]:
    """Enumerate visible top-level windows along with PID, state, and safety flags."""
    try:
        items = _window_inspector_service.list_windows(
            title_filter=title_contains,
            process_filter=process_name,
        )
    except WindowsAutomationError:
        event_manager.publish_sync(
            EventType.WINDOWS_DESKTOP_SESSION_UNAVAILABLE,
            {"reason": "Window enumeration unavailable on current session/platform."},
        )
        raise
    event_manager.publish_sync(EventType.WINDOWS_WINDOW_DETECTED, {"count": len(items)})
    return items


@router.get(
    "/filesystem/summary",
    response_model=FilesystemSummaryPayload,
    summary="Inspect read-only workspace folder counts and file categories",
)
def inspect_filesystem_summary(
    settings: Annotated[Settings, Depends(get_app_settings)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
    path: Annotated[str, Query()] = ".",
) -> FilesystemSummaryPayload:
    """Collect read-only directory summary inside confined workspace roots."""
    ctx = ToolContext(allowed_roots=settings.resolved_allowed_filesystem_roots, dry_run=True)
    validated = _filesystem_inspector_tool.validate_parameters({"action": "stats", "path": path})
    result = _filesystem_inspector_tool.execute(validated, ctx)
    event_manager.publish_sync(
        EventType.FILESYSTEM_SCAN_COMPLETED,
        {"path": path, "file_count": result.data.get("file_count", 0)},
    )
    return FilesystemSummaryPayload.model_validate(result.data)
