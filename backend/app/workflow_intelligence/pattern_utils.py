"""Shared pattern signature helper avoiding circular imports between detector and feedback."""

from app.models.automation_execution import AutomationExecution
from app.workflow_intelligence.workflow_pattern_detector import (
    compute_pattern_signature,
)


def compute_execution_signature_safe(execution: AutomationExecution) -> str | None:
    """Delegate signature generation for execution matching cleanly."""
    return compute_pattern_signature(execution)
