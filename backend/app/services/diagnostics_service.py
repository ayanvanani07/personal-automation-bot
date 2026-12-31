"""Redacted system diagnostics collector for runtime inspection and support exports."""

from __future__ import annotations

import logging
import platform
import re
import sys
from pathlib import Path
from typing import Any

from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi import Request
from sqlalchemy import desc, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.constants import IntegrationConnectionStatus, ScheduleStatus
from app.core.logging import redact_sensitive_text
from app.core.security import sanitize_payload_for_audit
from app.database.backup_manager import (
    get_last_recovery_event,
    get_sqlite_file_from_url,
    list_sqlite_backups,
    verify_sqlite_integrity,
)
from app.database.initialization import build_alembic_config
from app.database.session import get_engine, is_database_connected
from app.models.execution_log import ExecutionLog
from app.models.integration import IntegrationConnection
from app.models.memory import Memory
from app.models.schedule import Schedule
from app.models.tool import Tool
from app.schemas.common import SystemDiagnosticsResponse
from app.utils.datetime_utils import utc_now
from app.utils.path_utils import is_frozen

logger = logging.getLogger(__name__)

_TOKEN_FRAGMENT_RE = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9_]{12,}|gsk_[A-Za-z0-9_-]{12,}|sk-[A-Za-z0-9_-]{12,}|ya29\.[A-Za-z0-9_.-]{10,})"
)


def _sanitize_diagnostic_line(line: str) -> str:
    """Redact credentials, API keys, and local Windows user profile directory names."""
    redacted = redact_sensitive_text(line.rstrip("\r\n"))
    redacted = _TOKEN_FRAGMENT_RE.sub("[REDACTED_TOKEN]", redacted)
    home_str = str(Path.home())
    if home_str:
        redacted = redacted.replace(home_str, "~").replace(home_str.replace("\\", "/"), "~")
    return redacted


def _read_recent_redacted_logs(log_file: Path, *, max_lines: int = 50) -> list[str]:
    if not log_file.is_file():
        return []
    try:
        raw_lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    tail = raw_lines[-max_lines:]
    return [_sanitize_diagnostic_line(line) for line in tail if line.strip()]


def collect_system_diagnostics(
    request: Request,
    db: Session,
    settings: Settings,
) -> SystemDiagnosticsResponse:
    """Gather non-sensitive system health, DB, backup, subsystem, and log telemetry."""
    now = utc_now()
    started_at = getattr(request.app.state, "started_at", now)
    uptime_seconds = round(max(0.0, (now - started_at).total_seconds()), 2)

    db_connected = is_database_connected()
    dialect = "sqlite"
    alembic_current: str | None = None
    alembic_head: str | None = None
    wal_mode: str | None = None
    foreign_keys: int | None = None
    db_size_bytes: int | None = None
    integrity_ok = False

    db_path = get_sqlite_file_from_url(settings.resolved_database_url)
    if db_path is not None and db_path.is_file():
        db_size_bytes = db_path.stat().st_size
        integrity_ok, _ = verify_sqlite_integrity(db_path)

    try:
        engine = get_engine()
        dialect = engine.dialect.name
        with engine.connect() as conn:
            context = MigrationContext.configure(conn)
            heads = context.get_current_heads()
            alembic_current = ",".join(sorted(heads)) if heads else None
            if dialect == "sqlite":
                wal_mode = str(conn.execute(text("PRAGMA journal_mode;")).scalar() or "")
                fk_val = conn.execute(text("PRAGMA foreign_keys;")).scalar()
                foreign_keys = int(fk_val) if fk_val is not None else None
        cfg = build_alembic_config(settings.resolved_database_url)
        script_heads = ScriptDirectory.from_config(cfg).get_heads()
        alembic_head = ",".join(sorted(script_heads)) if script_heads else None
    except (RuntimeError, SQLAlchemyError, OSError) as exc:
        logger.debug("Diagnostics DB revision probe skipped: %s", exc.__class__.__name__)

    backups_dir = settings.resolved_storage_dir / "backups"
    backups = list_sqlite_backups(backups_dir)
    latest_backup_at = backups[0].created_at.isoformat() if backups else None

    log_file = settings.resolved_log_file
    log_file_size = log_file.stat().st_size if log_file.is_file() else 0

    registered_tools = int(db.scalar(select(func.count()).select_from(Tool)) or 0)
    enabled_tools = int(
        db.scalar(select(func.count()).select_from(Tool).where(Tool.enabled.is_(True))) or 0
    )
    active_schedules = int(
        db.scalar(
            select(func.count())
            .select_from(Schedule)
            .where(Schedule.status == ScheduleStatus.ACTIVE.value)
        )
        or 0
    )
    connected_integrations = int(
        db.scalar(
            select(func.count())
            .select_from(IntegrationConnection)
            .where(
                IntegrationConnection.connection_status
                == IntegrationConnectionStatus.CONNECTED.value
            )
        )
        or 0
    )
    active_memories = int(
        db.scalar(
            select(func.count()).select_from(Memory).where(Memory.is_archived.is_(False))
        )
        or 0
    )

    scheduler_mgr = getattr(request.app.state, "scheduler_manager", None)
    scheduler_running = bool(getattr(scheduler_mgr, "is_running", False))
    ai_provider_mgr = getattr(request.app.state, "ai_provider_manager", None)
    ai_provider_ids: list[str] = []
    if ai_provider_mgr is not None and hasattr(ai_provider_mgr, "factory"):
        try:
            ai_provider_ids = list(ai_provider_mgr.factory.list_provider_ids())
        except (AttributeError, RuntimeError) as exc:
            logger.debug("Diagnostics AI provider listing skipped: %s", exc.__class__.__name__)
            ai_provider_ids = []

    recent_audit_rows = list(
        db.scalars(
            select(ExecutionLog).order_by(desc(ExecutionLog.created_at)).limit(20)
        ).all()
    )
    recent_audit_events: list[dict[str, Any]] = []
    for row in recent_audit_rows:
        safe_meta = sanitize_payload_for_audit(row.metadata_json or {})
        recent_audit_events.append(
            {
                "id": str(row.id),
                "level": row.level,
                "event_type": row.event_type,
                "message": _sanitize_diagnostic_line(row.message),
                "metadata": safe_meta,
                "created_at": row.created_at.isoformat(),
            }
        )

    storage_display = _sanitize_diagnostic_line(str(settings.resolved_storage_dir))

    return SystemDiagnosticsResponse(
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        debug_mode=settings.debug,
        packaged=is_frozen(),
        python_version=sys.version.split()[0],
        platform=platform.platform(),
        uptime_seconds=uptime_seconds,
        database={
            "connected": db_connected,
            "dialect": dialect,
            "integrity_ok": integrity_ok,
            "alembic_current": alembic_current,
            "alembic_head": alembic_head,
            "wal_mode": wal_mode,
            "foreign_keys": foreign_keys,
            "size_bytes": db_size_bytes,
            "last_recovery_event": get_last_recovery_event(),
        },
        storage={
            "storage_dir": storage_display,
            "backups_count": len(backups),
            "latest_backup_at": latest_backup_at,
            "log_file_size_bytes": log_file_size,
        },
        subsystems={
            "ai_default_provider": settings.ai_default_provider,
            "ai_providers": ai_provider_ids,
            "scheduler_running": scheduler_running,
            "active_schedules_count": active_schedules,
            "registered_tools_count": registered_tools,
            "enabled_tools_count": enabled_tools,
            "connected_integrations_count": connected_integrations,
            "active_memories_count": active_memories,
        },
        recent_logs=_read_recent_redacted_logs(log_file, max_lines=50),
        recent_audit_events=recent_audit_events,
        generated_at=now,
    )
