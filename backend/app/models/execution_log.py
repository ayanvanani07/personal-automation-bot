"""ExecutionLog ORM model."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import LogLevel
from app.database.base import Base, UTCDateTime, UUIDPrimaryKeyMixin
from app.utils.datetime_utils import utc_now

if TYPE_CHECKING:
    from app.models.task import Task
    from app.models.task_step import TaskStep


class ExecutionLog(UUIDPrimaryKeyMixin, Base):
    """Persistent execution audit event record."""

    __tablename__ = "execution_logs"
    __table_args__ = (
        CheckConstraint(
            "level IN ('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL')",
            name="level_valid",
        ),
        Index("ix_execution_logs_task_id_created_at", "task_id", "created_at"),
    )

    task_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tasks.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    task_step_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("task_steps.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    level: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=LogLevel.INFO.value,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=utc_now,
        index=True,
    )

    task: Mapped["Task | None"] = relationship("Task", back_populates="execution_logs")
    task_step: Mapped["TaskStep | None"] = relationship(
        "TaskStep",
        back_populates="execution_logs",
    )
