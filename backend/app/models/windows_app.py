"""ORM model for user-registered custom Windows applications and safe launch preferences."""

from typing import Any

from sqlalchemy import JSON, Boolean, CheckConstraint, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class WindowsApplicationDefinition(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persisted user-registered Windows application entry (never stores window/key history)."""

    __tablename__ = "windows_application_definitions"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('custom', 'catalog_override')",
            name="source_type_valid",
        ),
    )

    app_id: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    executable_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="application")
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="custom")
    aliases: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    launch_preferences: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
