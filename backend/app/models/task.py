"""Task ORM model."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import TaskStatus
from app.database.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.approval import Approval
    from app.models.conversation import Conversation
    from app.models.execution_log import ExecutionLog
    from app.models.task_step import TaskStep


class Task(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persistent task record linked optionally to a conversation."""

    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'queued', 'running', 'awaiting_approval', "
            "'completed', 'failed', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint("priority >= 1 AND priority <= 10", name="priority_range"),
        Index("ix_tasks_status_created_at", "status", "created_at"),
    )

    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=TaskStatus.PENDING.value,
        index=True,
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    conversation: Mapped["Conversation | None"] = relationship(
        "Conversation",
        back_populates="tasks",
    )
    steps: Mapped[list["TaskStep"]] = relationship(
        "TaskStep",
        back_populates="task",
        order_by="TaskStep.sequence.asc()",
        passive_deletes=True,
    )
    execution_logs: Mapped[list["ExecutionLog"]] = relationship(
        "ExecutionLog",
        back_populates="task",
        order_by="ExecutionLog.created_at.asc()",
        passive_deletes=True,
    )
    approvals: Mapped[list["Approval"]] = relationship(
        "Approval",
        back_populates="task",
        order_by="Approval.requested_at.asc()",
        passive_deletes=True,
    )
