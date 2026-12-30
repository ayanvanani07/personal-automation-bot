"""Persistent WorkflowPattern, WorkflowRecommendation, and WorkflowFeedback ORM models (Phase 11)."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import WorkflowRecommendationStatus
from app.database.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin
from app.utils.datetime_utils import utc_now

if TYPE_CHECKING:
    from app.models.automation_execution import AutomationExecution
    from app.models.workflow import Workflow


class WorkflowPattern(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Repeated automation workflow sequence detected from persisted execution history."""

    __tablename__ = "workflow_patterns"
    __table_args__ = (
        CheckConstraint(
            "pattern_type IN "
            "('repeated_sequence', 'scheduled_candidate', 'integration_routine', "
            "'workspace_routine', 'custom_template')",
            name="pattern_type_valid",
        ),
        CheckConstraint("execution_count >= 0", name="execution_count_nonneg"),
        CheckConstraint("success_count >= 0", name="success_count_nonneg"),
        CheckConstraint("failure_count >= 0", name="failure_count_nonneg"),
        Index("ix_workflow_patterns_type_exec_count", "pattern_type", "execution_count"),
    )

    workflow_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workflows.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    pattern_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    pattern_signature: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False, index=True
    )
    workflow_definition: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    execution_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    success_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_execution_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("automation_executions.id", ondelete="SET NULL"),
        nullable=True,
    )
    last_executed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    workflow: Mapped["Workflow | None"] = relationship("Workflow")
    last_execution: Mapped["AutomationExecution | None"] = relationship("AutomationExecution")
    recommendations: Mapped[list["WorkflowRecommendation"]] = relationship(
        "WorkflowRecommendation",
        back_populates="pattern",
        cascade="all, delete-orphan",
    )
    feedback_entries: Mapped[list["WorkflowFeedback"]] = relationship(
        "WorkflowFeedback",
        back_populates="pattern",
        cascade="all, delete-orphan",
        order_by="WorkflowFeedback.created_at.desc()",
    )


class WorkflowRecommendation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Grounded workflow suggestion derived strictly from real execution statistics."""

    __tablename__ = "workflow_recommendations"
    __table_args__ = (
        CheckConstraint(
            "recommendation_type IN ('reusable_workflow', 'scheduled_workflow', 'optimization')",
            name="recommendation_type_valid",
        ),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'dismissed')",
            name="recommendation_status_valid",
        ),
        Index("ix_workflow_recommendations_status_created", "status", "created_at"),
    )

    workflow_pattern_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workflow_patterns.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    workflow_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workflows.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    recommendation_type: Mapped[str] = mapped_column(String(40), nullable=False)
    recommendation_key: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    estimated_benefit: Mapped[str | None] = mapped_column(String(300), nullable=True)
    suggested_definition: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=WorkflowRecommendationStatus.PENDING.value,
        index=True,
    )
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    pattern: Mapped["WorkflowPattern | None"] = relationship(
        "WorkflowPattern", back_populates="recommendations"
    )
    workflow: Mapped["Workflow | None"] = relationship("Workflow")


class WorkflowFeedback(UUIDPrimaryKeyMixin, Base):
    """User satisfaction feedback linked to completed executions and detected workflow patterns."""

    __tablename__ = "workflow_feedback"
    __table_args__ = (
        CheckConstraint(
            "user_rating IN "
            "('successful', 'partially_successful', 'failed', 'not_useful', 'needs_improvement')",
            name="user_rating_valid",
        ),
        Index("ix_workflow_feedback_pattern_created", "workflow_pattern_id", "created_at"),
    )

    workflow_pattern_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workflow_patterns.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    workflow_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workflows.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    execution_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("automation_executions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_rating: Mapped[str] = mapped_column(String(40), nullable=False)
    feedback_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=utc_now,
        index=True,
    )

    pattern: Mapped["WorkflowPattern | None"] = relationship(
        "WorkflowPattern", back_populates="feedback_entries"
    )
    workflow: Mapped["Workflow | None"] = relationship("Workflow")
    execution: Mapped["AutomationExecution"] = relationship("AutomationExecution")
