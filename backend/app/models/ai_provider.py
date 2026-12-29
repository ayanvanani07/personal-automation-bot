"""AIProviderConfig ORM model storing non-secret provider metadata and connectivity state."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, CheckConstraint, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import ProviderConnectionStatus
from app.database.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin


class AIProviderConfig(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persisted configuration, eligibility metadata, and live probe status per AI provider."""

    __tablename__ = "ai_provider_configs"
    __table_args__ = (
        CheckConstraint(
            "provider_type IN ('local', 'cloud')",
            name="provider_type_valid",
        ),
        CheckConstraint(
            "pricing_category IN "
            "('free_local', 'free_cloud_limited', 'paid', 'trial_only', 'unknown')",
            name="pricing_category_valid",
        ),
        CheckConstraint(
            "connection_status IN "
            "('unknown', 'connected', 'disconnected', 'unconfigured', "
            "'quota_exhausted', 'error', 'blocked')",
            name="connection_status_valid",
        ),
    )

    provider_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    provider_name: Mapped[str] = mapped_column(String(120), nullable=False)
    provider_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    pricing_category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)

    requires_api_key: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_payment_method: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_billing_account: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    supports_streaming: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    supports_structured_output: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    connection_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ProviderConnectionStatus.UNKNOWN.value,
    )
    connection_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    selected_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    configuration: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    free_tier_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    free_tier_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_tested_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
