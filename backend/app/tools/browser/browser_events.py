"""Sanitized WebSocket event helper for Playwright browser lifecycle and actions."""

from typing import Any

from app.core.logging import redact_sensitive_text
from app.core.security import sanitize_payload_for_audit
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.tools.browser.browser_security import sanitize_url_for_display


class BrowserEventPublisher:
    """Broadcast sanitized browser.* real-time updates without exposing cookies or page secrets."""

    def __init__(self, event_manager: EventManager | None = None) -> None:
        self._event_manager = event_manager

    def emit(self, event_type: EventType, payload: dict[str, Any]) -> None:
        if self._event_manager is None:
            return
        safe_payload: dict[str, Any] = {}
        for k, v in payload.items():
            if k in {"url", "final_url"} and isinstance(v, str):
                safe_payload[k] = sanitize_url_for_display(v)
            elif isinstance(v, str):
                safe_payload[k] = redact_sensitive_text(v)[:300]
            else:
                safe_payload[k] = v
        sanitized = sanitize_payload_for_audit(safe_payload)
        self._event_manager.publish_sync(
            event_type,
            sanitized if isinstance(sanitized, dict) else safe_payload,
        )
