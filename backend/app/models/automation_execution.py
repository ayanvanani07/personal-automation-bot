"""AutomationExecution and AutomationExecutionStep ORM persistence models."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import ExecutionStatus, ExecutionStepStatus
from app.database.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.ai_plan import AIPlan, AIPlanStep
    from app.models.approval import Approval
    from app.models.conversation import Conversation
    from app.models.task import Task
    from app.models.task_step import TaskStep


class AutomationExecution(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persistent execution run tied strictly 1:1 to a validated AIPlan and linked Task."""

    __tablename__ = "automation_executions"
    __table_args__ = (
        CheckConstraint(
            "status IN ("
            "'CREATED', 'VALIDATING', 'AWAITING_APPROVAL', 'READY', 'RUNNING', "
            "'PAUSED', 'CANCELLING', 'CANCELLED', 'COMPLETED', "
            "'PARTIALLY_COMPLETED', 'FAILED', 'BLOCKED')",
            name="status_valid",
        ),
        Index("ix_automation_executions_status_created_at", "status", "created_at"),
    )

    plan_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ai_plans.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
        index=True,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tasks.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ExecutionStatus.CREATED.value,
        index=True,
    )
    current_step_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    total_steps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_steps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_steps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_steps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    active_lock_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latest_event: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    recovery_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    plan: Mapped["AIPlan"] = relationship("AIPlan")
    conversation: Mapped["Conversation | None"] = relationship("Conversation")
    task: Mapped["Task"] = relationship("Task")
    steps: Mapped[list["AutomationExecutionStep"]] = relationship(
        "AutomationExecutionStep",
        back_populates="execution",
        cascade="all, delete-orphan",
        order_by="AutomationExecutionStep.sequence.asc()",
    )


class AutomationExecutionStep(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persistent execution step state bound to AIPlanStep, TaskStep, and optional Approval."""

    __tablename__ = "automation_execution_steps"
    __table_args__ = (
        UniqueConstraint("execution_id", "sequence", name="execution_id_sequence"),
        UniqueConstraint("execution_id", "step_id", name="execution_id_step_id"),
        CheckConstraint("sequence >= 1", name="sequence_positive"),
        CheckConstraint(
            "status IN ("
            "'PENDING', 'VALIDATING', 'AWAITING_APPROVAL', 'READY', 'RUNNING', "
            "'SUCCEEDED', 'FAILED', 'SKIPPED', 'BLOCKED', 'CANCELLED')",
            name="status_valid",
        ),
        CheckConstraint(
            "risk_level IN ('low', 'medium', 'high', 'critical')",
            name="risk_level_valid",
        ),
        CheckConstraint(
            "policy_decision IN ('allow', 'require_approval', 'deny')",
            name="policy_decision_valid",
        ),
    )

    execution_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("automation_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan_step_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ai_plan_steps.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    task_step_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("task_steps.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("approvals.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    step_id: Mapped[str] = mapped_column(String(64), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    tool_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    raw_parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    resolved_parameters: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    depends_on: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ExecutionStepStatus.PENDING.value,
        index=True,
    )
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    policy_decision: Mapped[str] = mapped_column(String(32), nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_destructive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approval_consumed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    result_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_data: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSON, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    execution: Mapped["AutomationExecution"] = relationship(
        "AutomationExecution",
        back_populates="steps",
    )
    plan_step: Mapped["AIPlanStep"] = relationship("AIPlanStep")
    task_step: Mapped["TaskStep"] = relationship("TaskStep")
    approval: Mapped["Approval | None"] = relationship("Approval")
