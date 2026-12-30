"""Sanitized WebSocket event emitter for Phase 10 integration lifecycle transitions."""

from typing import Any

from app.core.security import sanitize_payload_for_audit
from app.events.event_manager import EventManager
from app.events.event_types import EventType


class IntegrationEventPublisher:
    """Publish integration.* events ensuring tokens and secrets are never broadcast."""

    def __init__(self, event_manager: EventManager | None = None) -> None:
        self._events = event_manager

    def emit(self, event_type: EventType, payload: dict[str, Any]) -> None:
        if self._events is None:
            return
        sanitized = sanitize_payload_for_audit(payload)
        self._events.publish_sync(
            event_type,
            sanitized if isinstance(sanitized, dict) else {},
        )
