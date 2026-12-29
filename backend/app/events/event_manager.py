"""In-process event manager bridging sync services and async WebSocket broadcasts."""

import asyncio
from typing import Any

from app.core.security import sanitize_payload_for_audit
from app.events.event_types import EventType, RealtimeEvent
from app.events.websocket_manager import WebSocketManager


class EventManager:
    """Publish sanitized real-time events to connected WebSocket clients."""

    def __init__(self, websocket_manager: WebSocketManager | None = None) -> None:
        self.websocket_manager = websocket_manager or WebSocketManager()
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_event_loop(self, loop: asyncio.AbstractEventLoop | None) -> None:
        self._loop = loop

    async def publish(
        self,
        event_type: EventType,
        payload: dict[str, Any] | None = None,
    ) -> RealtimeEvent:
        sanitized = sanitize_payload_for_audit(payload or {})
        event = RealtimeEvent(event_type=event_type, payload=sanitized)
        await self.websocket_manager.broadcast_json(event.model_dump(mode="json"))
        return event

    def publish_sync(
        self,
        event_type: EventType,
        payload: dict[str, Any] | None = None,
    ) -> None:
        """Schedule event broadcast safely from synchronous route/service threads."""
        loop = self._loop
        if loop is None or loop.is_closed() or not loop.is_running():
            return
        sanitized = sanitize_payload_for_audit(payload or {})
        event = RealtimeEvent(event_type=event_type, payload=sanitized)
        data = event.model_dump(mode="json")
        loop.call_soon_threadsafe(
            lambda: asyncio.create_task(self.websocket_manager.broadcast_json(data))
        )
