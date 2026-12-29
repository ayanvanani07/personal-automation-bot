"""Persistent security and execution audit log manager."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import LogLevel
from app.core.security import sanitize_payload_for_audit
from app.models.execution_log import ExecutionLog
from app.utils.datetime_utils import utc_now


class AuditManager:
    """Record and query sanitized ExecutionLog audit entries."""

    def record(
        self,
        db: Session,
        *,
        event_type: str,
        message: str,
        level: LogLevel = LogLevel.INFO,
        task_id: UUID | None = None,
        task_step_id: UUID | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ExecutionLog:
        sanitized_meta = (
            sanitize_payload_for_audit(metadata) if metadata is not None else None
        )
        entry = ExecutionLog(
            task_id=task_id,
            task_step_id=task_step_id,
            level=level.value,
            event_type=event_type,
            message=message,
            metadata_json=sanitized_meta,
            created_at=utc_now(),
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        return entry

    def list_logs(
        self,
        db: Session,
        *,
        level: LogLevel | None = None,
        task_id: UUID | None = None,
        event_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ExecutionLog], int]:
        count_stmt = select(func.count()).select_from(ExecutionLog)
        items_stmt = select(ExecutionLog)

        if level is not None:
            count_stmt = count_stmt.where(ExecutionLog.level == level.value)
            items_stmt = items_stmt.where(ExecutionLog.level == level.value)
        if task_id is not None:
            count_stmt = count_stmt.where(ExecutionLog.task_id == task_id)
            items_stmt = items_stmt.where(ExecutionLog.task_id == task_id)
        if event_type is not None:
            count_stmt = count_stmt.where(ExecutionLog.event_type == event_type)
            items_stmt = items_stmt.where(ExecutionLog.event_type == event_type)

        total = db.scalar(count_stmt) or 0
        items = list(
            db.scalars(
                items_stmt.order_by(ExecutionLog.created_at.desc(), ExecutionLog.id.desc())
                .offset(offset)
                .limit(limit)
            ).all()
        )
        return items, int(total)
