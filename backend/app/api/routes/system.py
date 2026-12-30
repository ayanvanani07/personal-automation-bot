"""System runtime diagnostics, SQLite backup/restore, and redacted export endpoints."""

import platform
import sys
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.dependencies import get_app_settings, get_db_session
from app.core.config import Settings
from app.core.constants import LogLevel
from app.core.exceptions import DomainValidationError
from app.database.backup_manager import (
    create_sqlite_backup,
    get_sqlite_file_from_url,
    list_sqlite_backups,
    restore_sqlite_backup,
)
from app.database.session import get_engine, is_database_connected
from app.schemas.common import (
    DatabaseBackupItem,
    DatabaseRestoreResponse,
    SystemDiagnosticsResponse,
    SystemStatusResponse,
)
from app.security.audit_manager import AuditManager
from app.services.diagnostics_service import collect_system_diagnostics
from app.utils.datetime_utils import utc_now

router = APIRouter()
_audit = AuditManager()


@router.get("/status", response_model=SystemStatusResponse, summary="System runtime status")
def get_system_status(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> SystemStatusResponse:
    """Return non-sensitive runtime diagnostics for the desktop dashboard."""
    now = utc_now()
    started_at = getattr(request.app.state, "started_at", now)
    uptime_seconds = max(0.0, (now - started_at).total_seconds())

    db_connected = is_database_connected()
    dialect = "sqlite"
    try:
        dialect = get_engine().dialect.name
    except RuntimeError:
        pass

    return SystemStatusResponse(
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        api_prefix=settings.api_prefix,
        python_version=sys.version.split()[0],
        platform=platform.platform(),
        database_dialect=dialect,
        database_connected=db_connected,
        uptime_seconds=round(uptime_seconds, 2),
        timestamp=now,
    )


@router.get(
    "/diagnostics",
    response_model=SystemDiagnosticsResponse,
    summary="Comprehensive redacted runtime diagnostics",
)
def get_system_diagnostics(
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> SystemDiagnosticsResponse:
    """Return redacted database, storage, subsystem health, and sanitized log summaries."""
    return collect_system_diagnostics(request, db, settings)


@router.get(
    "/diagnostics/export",
    summary="Download a redacted diagnostic report bundle (JSON)",
)
def export_system_diagnostics(
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> JSONResponse:
    """Export sanitized diagnostic telemetry as a downloadable JSON attachment."""
    report = collect_system_diagnostics(request, db, settings)
    stamp = report.generated_at.strftime("%Y%m%d-%H%M%S")
    _audit.record(
        db,
        level=LogLevel.INFO,
        event_type="system.diagnostics.exported",
        message="Exported redacted diagnostics report.",
        metadata={"environment": settings.app_env, "version": settings.app_version},
    )
    return JSONResponse(
        content=report.model_dump(mode="json"),
        headers={
            "Content-Disposition": f'attachment; filename="pab-diagnostics-{stamp}.json"'
        },
    )


@router.get(
    "/backups",
    response_model=list[DatabaseBackupItem],
    summary="List local SQLite database backups",
)
def list_database_backups(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> list[DatabaseBackupItem]:
    """List verified SQLite backups ordered newest first."""
    backups_dir = settings.resolved_storage_dir / "backups"
    return [
        DatabaseBackupItem(
            filename=item.filename,
            reason=item.reason,
            size_bytes=item.size_bytes,
            sha256=item.sha256,
            integrity_ok=item.integrity_ok,
            created_at=item.created_at,
        )
        for item in list_sqlite_backups(backups_dir)
    ]


@router.post(
    "/backups",
    response_model=DatabaseBackupItem,
    status_code=status.HTTP_201_CREATED,
    summary="Create an immediate verified SQLite backup snapshot",
)
def create_database_backup(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> DatabaseBackupItem:
    """Create a crash-safe SQLite backup inside the local user backups directory."""
    db_path = get_sqlite_file_from_url(settings.resolved_database_url)
    if db_path is None:
        raise DomainValidationError("Backups are only supported for file-backed SQLite databases.")

    backups_dir = settings.resolved_storage_dir / "backups"
    created = create_sqlite_backup(db_path, backups_dir, reason="manual", verify=True)
    _audit.record(
        db,
        level=LogLevel.INFO,
        event_type="database.backup.created",
        message=f"Created SQLite backup '{created.filename}'.",
        metadata={"filename": created.filename, "size_bytes": created.size_bytes},
    )
    return DatabaseBackupItem(
        filename=created.filename,
        reason=created.reason,
        size_bytes=created.size_bytes,
        sha256=created.sha256,
        integrity_ok=created.integrity_ok,
        created_at=created.created_at,
    )


@router.post(
    "/backups/{filename}/restore",
    response_model=DatabaseRestoreResponse,
    summary="Verify and restore a local SQLite backup",
)
def restore_database_backup_endpoint(
    filename: str,
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> DatabaseRestoreResponse:
    """Safely verify and restore a previously created SQLite backup snapshot."""
    result = restore_sqlite_backup(settings, filename)
    return DatabaseRestoreResponse(
        restored_from=result.restored_from,
        pre_restore_backup=result.pre_restore_backup,
        integrity_ok=result.integrity_ok,
        restored_at=result.restored_at,
    )
