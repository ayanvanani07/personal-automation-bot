"""Real-time WebSocket event types and payload contracts."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.utils.datetime_utils import utc_now


class EventType(StrEnum):
    """Supported real-time server and client WebSocket events."""

    CONNECTED = "connected"
    PING = "ping"
    PONG = "pong"
    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_DECIDED = "approval.decided"
    TOOL_EXECUTED = "tool.executed"
    TOOL_UPDATED = "tool.updated"
    SETTING_UPDATED = "setting.updated"
    AUDIT_CREATED = "audit.created"
    AI_PROVIDER_STATUS_CHANGED = "ai.provider_status_changed"
    AI_MODEL_AVAILABILITY_CHANGED = "ai.model_availability_changed"
    AI_PROVIDER_CONNECTION_FAILED = "ai.provider_connection_failed"
    AI_PROVIDER_QUOTA_EXHAUSTED = "ai.provider_quota_exhausted"


class RealtimeEvent(BaseModel):
    """Standardized JSON message emitted over WebSocket."""

    event_type: EventType
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=utc_now)
