"""Privacy-safe WebSocket event publisher for Phase 11 memory lifecycle changes."""

from typing import Any
from uuid import UUID

from app.events.event_manager import EventManager
from app.events.event_types import EventType


class MemoryEventPublisher:
    """Broadcast memory.* events strictly with IDs/categories/counts (never plaintext content)."""

    def __init__(self, event_manager: EventManager | None = None) -> None:
        self._events = event_manager

    def emit(
        self,
        event_type: EventType,
        *,
        memory_id: UUID | None = None,
        category: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        if self._events is None:
            return
        payload: dict[str, Any] = {}
        if memory_id is not None:
            payload["memory_id"] = str(memory_id)
        if category is not None:
            payload["category"] = category
        if extra:
            for key, value in extra.items():
                if key not in {"content", "normalized_content", "title", "secret", "token"}:
                    payload[key] = value
        self._events.publish_sync(event_type, payload)
