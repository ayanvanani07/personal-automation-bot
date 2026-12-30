"""Managed Playwright browser session inspection, safe content snapshot, and artifact routes."""

from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.dependencies import get_app_settings, get_browser_manager, get_db_session
from app.core.config import Settings
from app.tools.browser.browser_manager import BrowserManager
from app.tools.browser.schemas import (
    BrowserArtifactListResponse,
    BrowserPageContentResponse,
    BrowserPageCreateRequest,
    BrowserPageInfo,
    BrowserSessionCreateRequest,
    BrowserSessionResponse,
)

router = APIRouter()

_INLINE_MEDIA_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

_DOWNLOAD_MEDIA_TYPES: dict[str, str] = {
    **_INLINE_MEDIA_TYPES,
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".json": "application/json",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".zip": "application/zip",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}


@router.get(
    "/sessions",
    response_model=list[BrowserSessionResponse],
    summary="List managed Playwright browser sessions",
)
def list_browser_sessions(
    manager: Annotated[BrowserManager, Depends(get_browser_manager)],
) -> list[BrowserSessionResponse]:
    """Return active and recoverable managed Chromium sessions without exposing cookies."""
    return manager.list_sessions()


@router.post(
    "/sessions",
    response_model=BrowserSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Launch a new isolated managed Chromium session",
)
def create_browser_session(
    payload: BrowserSessionCreateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[BrowserManager, Depends(get_browser_manager)],
) -> BrowserSessionResponse:
    """Create an isolated non-persistent Chromium browser session."""
    return manager.create_session(
        session_name=payload.session_name,
        headless=payload.headless,
        db=db,
    )


@router.get(
    "/sessions/{session_id}",
    response_model=BrowserSessionResponse,
    summary="Inspect managed browser session details",
)
def get_browser_session(
    session_id: UUID,
    manager: Annotated[BrowserManager, Depends(get_browser_manager)],
) -> BrowserSessionResponse:
    """Retrieve metadata and open tab summaries for one managed browser session."""
    return manager.get_session(session_id)


@router.delete(
    "/sessions/{session_id}",
    response_model=BrowserSessionResponse,
    summary="Close a managed Playwright browser session",
)
def close_browser_session(
    session_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[BrowserManager, Depends(get_browser_manager)],
) -> BrowserSessionResponse:
    """Close all tabs, browser context, and Chromium process for the specified session."""
    return manager.close_session(session_id, db=db)


@router.post(
    "/sessions/{session_id}/pages",
    response_model=BrowserPageInfo,
    status_code=status.HTTP_201_CREATED,
    summary="Open a new isolated tab inside a browser session",
)
def create_browser_page(
    session_id: UUID,
    payload: BrowserPageCreateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[BrowserManager, Depends(get_browser_manager)],
) -> BrowserPageInfo:
    """Create a tab (optionally validating and navigating to a safe URL)."""
    return manager.create_page(session_id, url=payload.url, db=db)


@router.post(
    "/sessions/{session_id}/pages/{page_id}/activate",
    response_model=BrowserSessionResponse,
    summary="Switch active tab in a browser session",
)
def activate_browser_page(
    session_id: UUID,
    page_id: str,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[BrowserManager, Depends(get_browser_manager)],
) -> BrowserSessionResponse:
    """Make the selected page active within the managed session."""
    return manager.switch_page(session_id, page_id=page_id, db=db)


@router.delete(
    "/sessions/{session_id}/pages/{page_id}",
    response_model=BrowserSessionResponse,
    summary="Close a tab inside a browser session",
)
def close_browser_page(
    session_id: UUID,
    page_id: str,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[BrowserManager, Depends(get_browser_manager)],
) -> BrowserSessionResponse:
    """Close a tab page cleanly while keeping session state synchronized."""
    return manager.close_page(session_id, page_id=page_id, db=db)


@router.get(
    "/sessions/{session_id}/content",
    response_model=BrowserPageContentResponse,
    summary="Inspect sanitized, untrusted-marked webpage content",
)
def inspect_browser_page_content(
    session_id: UUID,
    manager: Annotated[BrowserManager, Depends(get_browser_manager)],
    page_id: Annotated[str | None, Query()] = None,
) -> BrowserPageContentResponse:
    """Extract bounded visible text, headings, links, buttons, and safe form metadata."""
    return manager.get_full_snapshot(session_id, page_id=page_id)


@router.get(
    "/artifacts",
    response_model=BrowserArtifactListResponse,
    summary="List captured screenshots and downloaded browser files",
)
def list_browser_artifacts(
    settings: Annotated[Settings, Depends(get_app_settings)],
    manager: Annotated[BrowserManager, Depends(get_browser_manager)],
) -> BrowserArtifactListResponse:
    """Return metadata and safe API URLs for confined browser screenshots and downloads."""
    return manager.storage.list_artifacts(settings.api_prefix)


@router.get(
    "/artifacts/{kind}/{filename}",
    summary="Serve a confined browser screenshot or download artifact",
)
def get_browser_artifact(
    kind: str,
    filename: str,
    manager: Annotated[BrowserManager, Depends(get_browser_manager)],
) -> FileResponse:
    """Stream an authorized screenshot or download from confined storage/browser directories."""
    artifact_path: Path = manager.storage.resolve_artifact_for_read(kind, filename)
    ext = artifact_path.suffix.lower()
    if kind == "screenshots" and ext in _INLINE_MEDIA_TYPES:
        return FileResponse(
            path=artifact_path,
            media_type=_INLINE_MEDIA_TYPES[ext],
            content_disposition_type="inline",
        )
    media_type = _DOWNLOAD_MEDIA_TYPES.get(ext, "application/octet-stream")
    # Serve downloads and SVG/non-raster items as attachments so scripts cannot execute inline.
    return FileResponse(
        path=artifact_path,
        filename=artifact_path.name,
        media_type=media_type,
        content_disposition_type="attachment",
    )
