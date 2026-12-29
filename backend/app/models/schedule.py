"""Schedule persistence ORM model."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, Boolean, CheckConstraint, ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import TriggerType
from app.database.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.workflow import Workflow


class Schedule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persistent schedule definition (APScheduler runtime deferred to Phase 5)."""

    __tablename__ = "schedules"
    __table_args__ = (
        CheckConstraint(
            "trigger_type IN ('cron', 'interval', 'date')",
            name="trigger_type_valid",
        ),
    )

    workflow_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workflows.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(150), unique=True, index=True, nullable=False)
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
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    next_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True, index=True)

    workflow: Mapped["Workflow"] = relationship("Workflow", back_populates="schedules")
