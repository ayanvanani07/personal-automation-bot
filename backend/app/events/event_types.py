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
    AI_INTENT_DETECTED = "ai.intent_detected"
    AI_PLAN_GENERATED = "ai.plan_generated"
    AI_PLAN_VALIDATION_COMPLETED = "ai.plan_validation_completed"
    AI_CLARIFICATION_REQUIRED = "ai.clarification_required"
    AI_ORCHESTRATION_FAILED = "ai.orchestration_failed"
    AI_PROVIDER_REQUEST_STARTED = "ai.provider_request_started"
    AI_PROVIDER_REQUEST_COMPLETED = "ai.provider_request_completed"
    EXECUTION_CREATED = "execution.created"
    EXECUTION_VALIDATION_STARTED = "execution.validation_started"
    EXECUTION_VALIDATION_COMPLETED = "execution.validation_completed"
    EXECUTION_AWAITING_APPROVAL = "execution.awaiting_approval"
    EXECUTION_STARTED = "execution.started"
    EXECUTION_STEP_STARTED = "execution.step_started"
    EXECUTION_STEP_COMPLETED = "execution.step_completed"
    EXECUTION_STEP_FAILED = "execution.step_failed"
    EXECUTION_STEP_SKIPPED = "execution.step_skipped"
    EXECUTION_PROGRESS_UPDATED = "execution.progress_updated"
    EXECUTION_CANCELLATION_REQUESTED = "execution.cancellation_requested"
    EXECUTION_CANCELLED = "execution.cancelled"
    EXECUTION_COMPLETED = "execution.completed"
    EXECUTION_PARTIALLY_COMPLETED = "execution.partially_completed"
    EXECUTION_FAILED = "execution.failed"
    EXECUTION_BLOCKED = "execution.blocked"


class RealtimeEvent(BaseModel):
    """Standardized JSON message emitted over WebSocket."""

    event_type: EventType
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=utc_now)
