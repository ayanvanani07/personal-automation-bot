"""Active WebSocket connection tracking and JSON broadcast manager."""

import logging

from fastapi import WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)


class WebSocketManager:
    """Manage connected desktop WebSocket clients."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    @property
    def active_count(self) -> int:
        return len(self._connections)

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast_json(self, payload: dict[str, object]) -> None:
        if not self._connections:
            return
        stale: list[WebSocket] = []
        for connection in list(self._connections):
            try:
                await connection.send_json(payload)
            except (WebSocketDisconnect, RuntimeError, OSError) as exc:
                logger.debug("Removing closed WebSocket client (%s)", exc.__class__.__name__)
                stale.append(connection)
        for connection in stale:
            self._connections.discard(connection)
