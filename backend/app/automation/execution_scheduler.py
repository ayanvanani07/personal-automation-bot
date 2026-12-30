"""Dependency-aware deterministic scheduler for AutomationExecution steps."""

from collections import deque
from collections.abc import Sequence
from typing import Any

from app.automation.exceptions import ExecutionError
from app.core.constants import (
    ExecutionErrorCode,
    ExecutionStatus,
    ExecutionStepStatus,
)
from app.models.automation_execution import AutomationExecutionStep

_TERMINAL_STEP_STATUSES: frozenset[str] = frozenset(
    {
        ExecutionStepStatus.SUCCEEDED.value,
        ExecutionStepStatus.FAILED.value,
        ExecutionStepStatus.SKIPPED.value,
        ExecutionStepStatus.BLOCKED.value,
        ExecutionStepStatus.CANCELLED.value,
    }
)

_RUNNABLE_STEP_STATUSES: frozenset[str] = frozenset(
    {
        ExecutionStepStatus.PENDING.value,
        ExecutionStepStatus.READY.value,
        ExecutionStepStatus.AWAITING_APPROVAL.value,
    }
)

_FAILED_DEPENDENCY_STATUSES: frozenset[str] = frozenset(
    {
        ExecutionStepStatus.FAILED.value,
        ExecutionStepStatus.SKIPPED.value,
        ExecutionStepStatus.BLOCKED.value,
        ExecutionStepStatus.CANCELLED.value,
    }
)


class ExecutionScheduler:
    """Resolve sequential DAG execution order and enforce prerequisite integrity."""

    def validate_dependencies(self, steps: Sequence[AutomationExecutionStep]) -> None:
        """Verify step IDs are unique and dependencies form a valid DAG."""
        step_ids = [step.step_id for step in steps]
        known = set(step_ids)
        if len(step_ids) != len(known):
            raise ExecutionError(
                ExecutionErrorCode.DEPENDENCY_FAILED,
                "Execution contains duplicate step identifiers.",
            )

        in_degree: dict[str, int] = {sid: 0 for sid in step_ids}
        dependents: dict[str, list[str]] = {sid: [] for sid in step_ids}
        for step in steps:
            for dep in step.depends_on or []:
                dep_id = str(dep)
                if dep_id == step.step_id or dep_id not in known:
                    raise ExecutionError(
                        ExecutionErrorCode.DEPENDENCY_FAILED,
                        f"Step '{step.step_id}' declares missing or self dependency '{dep_id}'.",
                        details={"step_id": step.step_id, "dependency": dep_id},
                    )
                dependents[dep_id].append(step.step_id)
                in_degree[step.step_id] += 1

        queue: deque[str] = deque(sid for sid, degree in in_degree.items() if degree == 0)
        visited = 0
        while queue:
            current = queue.popleft()
            visited += 1
            for nxt in dependents[current]:
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    queue.append(nxt)

        if visited != len(step_ids):
            raise ExecutionError(
                ExecutionErrorCode.DEPENDENCY_FAILED,
                "Execution contains circular step dependencies.",
            )

    def find_steps_with_failed_dependencies(
        self,
        steps: Sequence[AutomationExecutionStep],
    ) -> list[tuple[AutomationExecutionStep, list[str]]]:
        """Return unstarted steps whose prerequisites failed, skipped, blocked, or cancelled."""
        by_id = {step.step_id: step for step in steps}
        blocked_steps: list[tuple[AutomationExecutionStep, list[str]]] = []
        for step in sorted(steps, key=lambda item: item.sequence):
            if step.status not in _RUNNABLE_STEP_STATUSES:
                continue
            bad_deps = [
                str(dep_id)
                for dep_id in (step.depends_on or [])
                if str(dep_id) not in by_id
                or by_id[str(dep_id)].status in _FAILED_DEPENDENCY_STATUSES
            ]
            if bad_deps:
                blocked_steps.append((step, bad_deps))
        return blocked_steps

    def next_eligible_step(
        self,
        steps: Sequence[AutomationExecutionStep],
    ) -> AutomationExecutionStep | None:
        """Select the next sequential step whose prerequisites have all SUCCEEDED."""
        by_id = {step.step_id: step for step in steps}
        for step in sorted(steps, key=lambda item: item.sequence):
            if step.status not in _RUNNABLE_STEP_STATUSES:
                continue
            deps = [str(dep_id) for dep_id in (step.depends_on or [])]
            if all(
                dep_id in by_id and by_id[dep_id].status == ExecutionStepStatus.SUCCEEDED.value
                for dep_id in deps
            ):
                return step
        return None

    def build_prerequisite_outputs(
        self,
        steps: Sequence[AutomationExecutionStep],
        target_step: AutomationExecutionStep,
    ) -> dict[str, dict[str, Any]]:
        """Expose bounded outputs strictly for direct declared prerequisite steps."""
        by_id = {step.step_id: step for step in steps}
        outputs: dict[str, dict[str, Any]] = {}
        for dep_id in target_step.depends_on or []:
            dep_key = str(dep_id)
            dep_step = by_id.get(dep_key)
            if (
                dep_step is not None
                and dep_step.status == ExecutionStepStatus.SUCCEEDED.value
                and isinstance(dep_step.output_data, dict)
            ):
                outputs[dep_key] = dep_step.output_data
        return outputs

    def summarize_final_status(
        self,
        steps: Sequence[AutomationExecutionStep],
        *,
        cancellation_requested: bool,
    ) -> ExecutionStatus:
        """Derive authoritative execution end-state strictly from persisted step outcomes."""
        if cancellation_requested:
            return ExecutionStatus.CANCELLED

        if not steps:
            return ExecutionStatus.FAILED

        statuses = [step.status for step in steps]
        if any(status not in _TERMINAL_STEP_STATUSES for status in statuses):
            return ExecutionStatus.PARTIALLY_COMPLETED

        succeeded = sum(1 for s in statuses if s == ExecutionStepStatus.SUCCEEDED.value)
        failed = sum(1 for s in statuses if s == ExecutionStepStatus.FAILED.value)
        blocked = sum(1 for s in statuses if s == ExecutionStepStatus.BLOCKED.value)
        cancelled = sum(1 for s in statuses if s == ExecutionStepStatus.CANCELLED.value)

        if succeeded == len(statuses):
            return ExecutionStatus.COMPLETED
        if cancelled > 0 and failed == 0 and blocked == 0 and succeeded == 0:
            return ExecutionStatus.CANCELLED
        if succeeded > 0:
            return ExecutionStatus.PARTIALLY_COMPLETED
        if failed > 0:
            return ExecutionStatus.FAILED
        if blocked > 0:
            return ExecutionStatus.BLOCKED
        return ExecutionStatus.FAILED
