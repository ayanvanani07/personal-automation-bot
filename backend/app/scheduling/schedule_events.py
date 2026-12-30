"""Sanitized real-time WebSocket event publisher for Phase 9 scheduling."""

from typing import Any

from app.core.security import sanitize_payload_for_audit
from app.events.event_manager import EventManager
from app.events.event_types import EventType


class ScheduleEventPublisher:
    """Publish schedule.* events without leaking credentials or sensitive parameters."""

    def __init__(self, event_manager: EventManager | None = None) -> None:
        self._event_manager = event_manager

    def emit(self, event_type: EventType, payload: dict[str, Any]) -> None:
        if self._event_manager is None:
            return
        safe_payload = sanitize_payload_for_audit(payload)
        self._event_manager.publish_sync(
            event_type,
            safe_payload if isinstance(safe_payload, dict) else {},
        )
