"""Sanitized WebSocket execution event publisher reusing EventManager."""

from typing import Any

from app.core.security import sanitize_payload_for_audit
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.models.automation_execution import AutomationExecution


class ExecutionEventManager:
    """Publish sanitized execution lifecycle events over the shared EventManager."""

    def __init__(self, event_manager: EventManager | None = None) -> None:
        self._event_manager = event_manager

    def emit(
        self,
        execution: AutomationExecution,
        event_type: EventType,
        extra: dict[str, Any] | None = None,
    ) -> None:
        execution.latest_event = event_type.value
        if self._event_manager is None:
            return
        payload: dict[str, Any] = {
            "execution_id": str(execution.id),
            "plan_id": str(execution.plan_id),
            "status": execution.status,
            "current_step_id": execution.current_step_id,
            "total_steps": execution.total_steps,
            "completed_steps": execution.completed_steps,
            "failed_steps": execution.failed_steps,
            "skipped_steps": execution.skipped_steps,
        }
        if extra:
            payload.update(extra)
        self._event_manager.publish_sync(
            event_type,
            sanitize_payload_for_audit(payload),
        )
