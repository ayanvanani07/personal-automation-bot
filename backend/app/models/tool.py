"""Tool persistence ORM model."""

from typing import Any

from sqlalchemy import JSON, Boolean, CheckConstraint, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Tool(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persistent configuration record for automation tools (registry deferred to Phase 3)."""

    __tablename__ = "tools"
    __table_args__ = (
        CheckConstraint(
            "category IN ('filesystem', 'desktop', 'browser', 'system', 'integration', "
            "'windows_application', 'windows_window', 'windows_input', 'process')",
            name="category_valid",
        ),
    )

    name: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    configuration: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
