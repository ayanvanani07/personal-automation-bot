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


class RealtimeEvent(BaseModel):
    """Standardized JSON message emitted over WebSocket."""

    event_type: EventType
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=utc_now)
