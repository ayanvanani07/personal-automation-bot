"""AIPlan and AIPlanStep ORM models for persistent validated orchestration plans."""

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

from app.core.constants import AIPlanStatus, PlanComplexity
from app.database.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin
from app.utils.datetime_utils import utc_now

if TYPE_CHECKING:
    from app.models.conversation import Conversation


class AIPlan(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Structured AI plan proposal linked to a conversation (never stores secrets)."""

    __tablename__ = "ai_plans"
    __table_args__ = (
        CheckConstraint(
            "intent IN ("
            "'GENERAL_QUESTION', 'OPEN_APPLICATION', 'FILE_OPERATION', "
            "'DIRECTORY_OPERATION', 'SYSTEM_INFORMATION', 'PROCESS_INFORMATION', "
            "'BROWSER_TASK', 'EMAIL_TASK', 'CALENDAR_TASK', 'REMINDER_TASK', "
            "'WORKFLOW_REQUEST', 'MULTI_STEP_TASK', 'CLARIFICATION_REQUIRED', "
            "'UNSUPPORTED_REQUEST')",
            name="intent_valid",
        ),
        CheckConstraint(
            "status IN ("
            "'proposed', 'clarification_required', 'validated', "
            "'awaiting_approval', 'blocked', 'validation_failed', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint(
            "estimated_complexity IN ('LOW', 'MEDIUM', 'HIGH')",
            name="complexity_valid",
        ),
        CheckConstraint("confidence >= 0.0 AND confidence <= 1.0", name="confidence_range"),
        Index("ix_ai_plans_conversation_id_created_at", "conversation_id", "created_at"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    intent: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    user_request: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    user_explanation: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=AIPlanStatus.PROPOSED.value,
        index=True,
    )
    estimated_complexity: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=PlanComplexity.LOW.value,
    )
    requires_clarification: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    clarification_question: Mapped[str | None] = mapped_column(Text, nullable=True)
    collected_parameters: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    missing_parameters: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    validation_errors: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    provider_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_validated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    conversation: Mapped["Conversation"] = relationship("Conversation", back_populates="plans")
    steps: Mapped[list["AIPlanStep"]] = relationship(
        "AIPlanStep",
        back_populates="plan",
        cascade="all, delete-orphan",
        order_by="AIPlanStep.sequence.asc()",
    )


class AIPlanStep(UUIDPrimaryKeyMixin, Base):
    """Single validated plan step with server-recalculated risk and policy decisions."""

    __tablename__ = "ai_plan_steps"
    __table_args__ = (
        UniqueConstraint("plan_id", "sequence", name="plan_id_sequence"),
        UniqueConstraint("plan_id", "step_id", name="plan_id_step_id"),
        CheckConstraint("sequence >= 1", name="sequence_positive"),
        CheckConstraint(
            "risk_level IN ('low', 'medium', 'high', 'critical')",
            name="risk_level_valid",
        ),
        CheckConstraint(
            "policy_decision IN ('allow', 'require_approval', 'deny')",
            name="policy_decision_valid",
        ),
        CheckConstraint(
            "validation_status IN ('valid', 'blocked', 'invalid')",
            name="validation_status_valid",
        ),
    )

    plan_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ai_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step_id: Mapped[str] = mapped_column(String(64), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    tool_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    depends_on: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    policy_decision: Mapped[str] = mapped_column(String(32), nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    policy_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    validation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="valid")
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=utc_now,
    )

    plan: Mapped["AIPlan"] = relationship("AIPlan", back_populates="steps")
