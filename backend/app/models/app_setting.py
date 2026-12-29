"""AppSetting ORM model."""

from sqlalchemy import CheckConstraint, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import SettingValueType
from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class AppSetting(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Typed non-secret application configuration stored in the database."""

    __tablename__ = "app_settings"
    __table_args__ = (
        CheckConstraint(
            "value_type IN ('string', 'integer', 'float', 'boolean', 'json')",
            name="value_type_valid",
        ),
    )

    key: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=SettingValueType.STRING.value,
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
