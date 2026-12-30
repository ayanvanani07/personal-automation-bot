"""Thread-safe cooperative cancellation coordination for active executions."""

import threading
from uuid import UUID


class ExecutionCancellationRegistry:
    """Coordinate safe in-process cancellation signals keyed by execution ID."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tokens: dict[UUID, threading.Event] = {}

    def register(self, execution_id: UUID) -> threading.Event:
        """Create or retrieve a cancellation event for an active execution."""
        with self._lock:
            token = self._tokens.get(execution_id)
            if token is None:
                token = threading.Event()
                self._tokens[execution_id] = token
            return token

    def request_cancel(self, execution_id: UUID) -> threading.Event:
        """Signal cooperative cancellation for an execution."""
        with self._lock:
            token = self._tokens.get(execution_id)
            if token is None:
                token = threading.Event()
                self._tokens[execution_id] = token
            token.set()
            return token

    def is_cancelled(self, execution_id: UUID) -> bool:
        """Return True if cooperative cancellation has been requested."""
        with self._lock:
            token = self._tokens.get(execution_id)
            return bool(token and token.is_set())

    def clear(self, execution_id: UUID) -> None:
        """Release tracking state once an execution reaches rest/termination."""
        with self._lock:
            self._tokens.pop(execution_id, None)
