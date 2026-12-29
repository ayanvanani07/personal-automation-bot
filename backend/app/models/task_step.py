"""TaskStep ORM model."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import TaskStepStatus
from app.database.base import Base, UTCDateTime, UUIDPrimaryKeyMixin
from app.utils.datetime_utils import utc_now

if TYPE_CHECKING:
    from app.models.approval import Approval
    from app.models.execution_log import ExecutionLog
    from app.models.task import Task


class TaskStep(UUIDPrimaryKeyMixin, Base):
    """Ordered execution step belonging to a Task."""

    __tablename__ = "task_steps"
    __table_args__ = (
        UniqueConstraint("task_id", "sequence", name="task_id_sequence"),
        CheckConstraint("sequence >= 1", name="sequence_positive"),
        CheckConstraint(
            "status IN ('pending', 'running', 'awaiting_approval', "
            "'completed', 'failed', 'skipped', 'cancelled')",
            name="status_valid",
        ),
    )

    task_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tasks.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=TaskStepStatus.PENDING.value,
        index=True,
    )
    input_data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    output_data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=utc_now,
    )
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    task: Mapped["Task"] = relationship("Task", back_populates="steps")
    approvals: Mapped[list["Approval"]] = relationship(
        "Approval",
        back_populates="task_step",
        passive_deletes=True,
    )
    execution_logs: Mapped[list["ExecutionLog"]] = relationship(
        "ExecutionLog",
        back_populates="task_step",
        passive_deletes=True,
    )
