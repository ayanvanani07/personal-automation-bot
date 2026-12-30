"""Secure plan-driven automation execution engine (Phase 6)."""

from app.automation.engine import AutomationEngine
from app.automation.exceptions import ExecutionError
from app.automation.execution_cancellation import ExecutionCancellationRegistry
from app.automation.execution_context import SafeExecutionContext
from app.automation.execution_events import ExecutionEventManager
from app.automation.execution_manager import ExecutionManager
from app.automation.execution_scheduler import ExecutionScheduler
from app.automation.execution_validator import ExecutionValidator
from app.automation.step_executor import StepExecutor

__all__ = [
    "AutomationEngine",
    "ExecutionCancellationRegistry",
    "ExecutionError",
    "ExecutionEventManager",
    "ExecutionManager",
    "ExecutionScheduler",
    "ExecutionValidator",
    "SafeExecutionContext",
    "StepExecutor",
]
