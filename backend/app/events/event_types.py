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
    WINDOWS_APPLICATION_DISCOVERED = "windows.application_discovered"
    WINDOWS_APPLICATION_LAUNCHED = "windows.application_launched"
    WINDOWS_APPLICATION_LAUNCH_FAILED = "windows.application_launch_failed"
    WINDOWS_WINDOW_DETECTED = "windows.window_detected"
    WINDOWS_WINDOW_STATE_CHANGED = "windows.window_state_changed"
    WINDOWS_WINDOW_CLOSED = "windows.window_closed"
    WINDOWS_DESKTOP_SESSION_UNAVAILABLE = "windows.desktop_session_unavailable"
    FILESYSTEM_SCAN_COMPLETED = "filesystem.scan_completed"
    FILESYSTEM_ORGANIZATION_PROPOSED = "filesystem.organization_proposed"
    FILESYSTEM_ORGANIZATION_COMPLETED = "filesystem.organization_completed"
    SYSTEM_METRICS_UPDATED = "system.metrics_updated"
    PROCESS_APPLICATION_DETECTED = "process.application_detected"
    PROCESS_TERMINATION_REQUESTED = "process.termination_requested"
    PROCESS_TERMINATION_COMPLETED = "process.termination_completed"
    BROWSER_SESSION_CREATED = "browser.session_created"
    BROWSER_SESSION_CLOSED = "browser.session_closed"
    BROWSER_SESSION_FAILED = "browser.session_failed"
    BROWSER_PAGE_CREATED = "browser.page_created"
    BROWSER_PAGE_CLOSED = "browser.page_closed"
    BROWSER_NAVIGATION_STARTED = "browser.navigation_started"
    BROWSER_NAVIGATION_COMPLETED = "browser.navigation_completed"
    BROWSER_NAVIGATION_FAILED = "browser.navigation_failed"
    BROWSER_INTERACTION_STARTED = "browser.interaction_started"
    BROWSER_INTERACTION_COMPLETED = "browser.interaction_completed"
    BROWSER_INTERACTION_FAILED = "browser.interaction_failed"
    BROWSER_DOWNLOAD_STARTED = "browser.download_started"
    BROWSER_DOWNLOAD_COMPLETED = "browser.download_completed"
    BROWSER_DOWNLOAD_FAILED = "browser.download_failed"
    BROWSER_SCREENSHOT_CREATED = "browser.screenshot_created"
    BROWSER_SESSION_DISCONNECTED = "browser.session_disconnected"


class RealtimeEvent(BaseModel):
    """Standardized JSON message emitted over WebSocket."""

    event_type: EventType
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=utc_now)
