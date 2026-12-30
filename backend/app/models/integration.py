"""Persistent IntegrationConnection and IntegrationSyncState ORM models (Phase 10)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import IntegrationConnectionStatus, IntegrationSyncStatus
from app.database.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin


class IntegrationConnection(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Connected external account metadata referencing encrypted vault credentials only."""

    __tablename__ = "integration_connections"
    __table_args__ = (
        CheckConstraint(
            "provider IN ('gmail', 'google_calendar', 'github')",
            name="provider_valid",
        ),
        CheckConstraint(
            "connection_status IN "
            "('disconnected', 'connecting', 'connected', 'expired', 'revoked', 'error')",
            name="connection_status_valid",
        ),
        UniqueConstraint("provider", "account_identifier", name="provider_account"),
        Index("ix_integration_connections_provider_status", "provider", "connection_status"),
    )

    provider: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    account_identifier: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    connection_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=IntegrationConnectionStatus.DISCONNECTED.value,
        index=True,
    )
    credential_ref: Mapped[str | None] = mapped_column(String(180), nullable=True, unique=True)
    granted_scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    connected_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_health_check_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    sync_states: Mapped[list["IntegrationSyncState"]] = relationship(
        "IntegrationSyncState",
        back_populates="connection",
        cascade="all, delete-orphan",
        order_by="IntegrationSyncState.resource_type.asc()",
    )


class IntegrationSyncState(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Incremental synchronization cursor and status per external resource stream."""

    __tablename__ = "integration_sync_states"
    __table_args__ = (
        CheckConstraint(
            "sync_status IN ('idle', 'syncing', 'completed', 'failed')",
            name="sync_status_valid",
        ),
        UniqueConstraint("connection_id", "resource_type", name="connection_resource"),
    )

    connection_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("integration_connections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    resource_type: Mapped[str] = mapped_column(String(80), nullable=False)
    sync_cursor: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    sync_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=IntegrationSyncStatus.IDLE.value,
        index=True,
    )
    error_information: Mapped[str | None] = mapped_column(Text, nullable=True)

    connection: Mapped["IntegrationConnection"] = relationship(
        "IntegrationConnection",
        back_populates="sync_states",
    )
