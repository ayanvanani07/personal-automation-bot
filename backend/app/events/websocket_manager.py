"""Active WebSocket connection tracking and JSON broadcast manager."""

import logging

from fastapi import WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)


class WebSocketManager:
    """Manage connected desktop WebSocket clients with bounded concurrency."""

    def __init__(self, *, max_connections: int = 32) -> None:
        self._connections: set[WebSocket] = set()
        self._max_connections = max(1, int(max_connections))

    @property
    def active_count(self) -> int:
        return len(self._connections)

    @property
    def max_connections(self) -> int:
        return self._max_connections

    def is_at_capacity(self) -> bool:
        return len(self._connections) >= self._max_connections

    async def connect(self, websocket: WebSocket) -> bool:
        if self.is_at_capacity():
            await websocket.close(code=1013, reason="WebSocket connection capacity reached.")
            return False
        await websocket.accept()
        self._connections.add(websocket)
        return True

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
