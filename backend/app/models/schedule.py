"""Persistent Schedule and ScheduleExecution ORM models (Phase 9)."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import (
    DSTResolutionPolicy,
    ScheduleApprovalPolicy,
    ScheduleExecutionStatus,
    ScheduleMisfirePolicy,
    ScheduleStatus,
    TriggerType,
)
from app.database.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin
from app.utils.datetime_utils import utc_now

if TYPE_CHECKING:
    from app.models.ai_plan import AIPlan
    from app.models.automation_execution import AutomationExecution
    from app.models.workflow import Workflow


class Schedule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persistent schedule definition linked to a validated AIPlan and/or Workflow."""

    __tablename__ = "schedules"
    __table_args__ = (
        CheckConstraint(
            "trigger_type IN ('cron', 'interval', 'date')",
            name="trigger_type_valid",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'PAUSED', 'DISABLED', 'COMPLETED', 'FAILED', 'CANCELLED')",
            name="status_valid",
        ),
        CheckConstraint(
            "misfire_policy IN ('SKIP', 'RUN_ONCE_AFTER_RESTART', 'RUN_IF_WITHIN_GRACE_PERIOD')",
            name="misfire_policy_valid",
        ),
        CheckConstraint(
            "approval_policy IN ('WAIT_FOR_APPROVAL', 'SKIP_IF_APPROVAL_REQUIRED')",
            name="approval_policy_valid",
        ),
        CheckConstraint(
            "dst_policy IN ('EARLIER', 'LATER', 'SKIP', 'RAISE')",
            name="dst_policy_valid",
        ),
        Index("ix_schedules_status_next_run_at", "status", "next_run_at"),
    )

    workflow_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workflows.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ai_plans.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(150), unique=True, index=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    trigger_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=TriggerType.CRON.value,
    )
    trigger_configuration: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    plan_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    timezone: Mapped[str] = mapped_column(String(100), nullable=False, default="UTC", server_default="UTC")
    dst_policy: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=DSTResolutionPolicy.EARLIER.value,
        server_default=DSTResolutionPolicy.EARLIER.value,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ScheduleStatus.ACTIVE.value,
        server_default=ScheduleStatus.ACTIVE.value,
        index=True,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    misfire_policy: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default=ScheduleMisfirePolicy.SKIP.value,
        server_default=ScheduleMisfirePolicy.SKIP.value,
    )
    grace_period_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=300, server_default="300"
    )
    approval_policy: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default=ScheduleApprovalPolicy.WAIT_FOR_APPROVAL.value,
        server_default=ScheduleApprovalPolicy.WAIT_FOR_APPROVAL.value,
    )
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    retry_backoff_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=30, server_default="30"
    )
    max_frequency_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=60, server_default="60"
    )
    created_by: Mapped[str] = mapped_column(
        String(100), nullable=False, default="user", server_default="user"
    )
    next_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True, index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    disabled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    workflow: Mapped["Workflow | None"] = relationship("Workflow", back_populates="schedules")
    plan: Mapped["AIPlan | None"] = relationship("AIPlan")
    executions: Mapped[list["ScheduleExecution"]] = relationship(
        "ScheduleExecution",
        back_populates="schedule",
        passive_deletes=True,
        order_by="ScheduleExecution.created_at.desc()",
    )


class ScheduleExecution(UUIDPrimaryKeyMixin, Base):
    """Auditable per-occurrence record preserving execution history even if Schedule is deleted."""

    __tablename__ = "schedule_executions"
    __table_args__ = (
        CheckConstraint(
            "execution_status IN ("
            "'CLAIMED', 'RUNNING', 'AWAITING_APPROVAL', 'COMPLETED', "
            "'PARTIALLY_COMPLETED', 'FAILED', 'SKIPPED', 'BLOCKED', 'CANCELLED', 'RETRYING')",
            name="execution_status_valid",
        ),
        Index("ix_schedule_executions_schedule_id_scheduled_time", "schedule_id", "scheduled_time"),
    )

    schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("schedules.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    schedule_name: Mapped[str] = mapped_column(String(150), nullable=False)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ai_plans.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    execution_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("automation_executions.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
        index=True,
    )
    claim_key: Mapped[str] = mapped_column(String(180), unique=True, index=True, nullable=False)
    scheduled_time: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    actual_start_time: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    completion_time: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    execution_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ScheduleExecutionStatus.CLAIMED.value,
        index=True,
    )
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_information: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_misfire: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recovery_reason: Mapped[str | None] = mapped_column(String(160), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=utc_now,
        index=True,
    )

    schedule: Mapped["Schedule | None"] = relationship("Schedule", back_populates="executions")
    plan: Mapped["AIPlan | None"] = relationship("AIPlan")
    execution: Mapped["AutomationExecution | None"] = relationship("AutomationExecution")
