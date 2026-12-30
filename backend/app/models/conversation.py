"""Conversation ORM model."""

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import ConversationStatus
from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.ai_plan import AIPlan
    from app.models.message import Message
    from app.models.task import Task


class Conversation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persistent user-assistant conversation thread."""

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'archived')", name="status_valid"),
    )

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ConversationStatus.ACTIVE.value,
        index=True,
    )

    messages: Mapped[list["Message"]] = relationship(
        "Message",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.created_at.asc()",
    )
    tasks: Mapped[list["Task"]] = relationship(
        "Task",
        back_populates="conversation",
        passive_deletes=True,
    )
    plans: Mapped[list["AIPlan"]] = relationship(
        "AIPlan",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="AIPlan.created_at.desc()",
    )
