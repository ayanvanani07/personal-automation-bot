"""Grounded repeated-workflow pattern detector operating on real execution history."""

import hashlib
import json
from collections import defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.constants import (
    ExecutionStatus,
    OrchestrationIntent,
    WorkflowPatternType,
)
from app.core.security import sanitize_payload_for_audit
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.models.automation_execution import AutomationExecution
from app.models.workflow_intelligence import WorkflowPattern
from app.utils.datetime_utils import utc_now

_RELEVANT_PARAM_HINTS = ("action", "repository", "app_name", "directory", "path", "calendar_id")


def compute_pattern_signature(execution: AutomationExecution) -> str | None:
    """Compute canonical deterministic fingerprint of ordered tool sequence and parameter shape."""
    if not execution.steps:
        return None
    sequence_spec: list[dict[str, Any]] = []
    for step in sorted(execution.steps, key=lambda s: s.sequence):
        params = step.raw_parameters if isinstance(step.raw_parameters, dict) else {}
        hint_values = {
            k: str(params[k]).strip().lower()[:80]
            for k in _RELEVANT_PARAM_HINTS
            if k in params and params[k] is not None
        }
        sequence_spec.append(
            {
                "tool": step.tool_name,
                "keys": sorted(str(k) for k in params),
                "hints": hint_values,
                "depends_count": len(step.depends_on or []),
            }
        )
    encoded = json.dumps(sequence_spec, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _classify_pattern_type(tools: list[str], intent_str: str | None) -> WorkflowPatternType:
    if any(t.startswith(("gmail_", "calendar_", "github_")) for t in tools):
        return WorkflowPatternType.INTEGRATION_ROUTINE
    if intent_str in {
        OrchestrationIntent.OPEN_APPLICATION.value,
        OrchestrationIntent.DIRECTORY_OPERATION.value,
        OrchestrationIntent.FILE_OPERATION.value,
    } or any(t in {"windows_apps", "filesystem_organizer"} for t in tools):
        return WorkflowPatternType.WORKSPACE_ROUTINE
    if len(tools) >= 2:
        return WorkflowPatternType.REPEATED_SEQUENCE
    return WorkflowPatternType.WORKSPACE_ROUTINE


def _build_pattern_name_and_desc(executions: list[AutomationExecution], tools: list[str]) -> tuple[str, str]:
    latest = executions[0]
    if latest.plan is not None and latest.plan.summary:
        name = latest.plan.summary.strip()[:160]
    elif len(tools) == 1:
        name = f"Routine: {tools[0]}"
    else:
        name = f"Workflow: {' -> '.join(tools[:3])}"
        if len(tools) > 3:
            name += f" (+{len(tools) - 3})"

    desc = (
        f"Detected from {len(executions)} automation execution(s) using tools: "
        f"{', '.join(tools)}."
    )
    return name[:180], desc


def _build_sanitized_workflow_definition(
    executions: list[AutomationExecution],
) -> dict[str, Any]:
    # Prefer the most recent successful run cleanly so template parameters stay valid
    exemplar = next(
        (ex for ex in executions if ex.status == ExecutionStatus.COMPLETED.value),
        executions[0],
    )
    ordered_steps = sorted(exemplar.steps, key=lambda s: s.sequence)
    steps_def: list[dict[str, Any]] = []
    for st in ordered_steps:
        steps_def.append(
            {
                "step_id": st.step_id,
                "tool_name": st.tool_name,
                "description": st.description,
                "parameters": sanitize_payload_for_audit(dict(st.raw_parameters or {})),
                "depends_on": list(st.depends_on or []),
            }
        )

    observed_hours = sorted(
        {
            (ex.started_at or ex.created_at).hour
            for ex in executions
            if (ex.started_at or ex.created_at) is not None
        }
    )
    intent_val = exemplar.plan.intent if exemplar.plan is not None else OrchestrationIntent.WORKFLOW_REQUEST.value
    return {
        "steps": steps_def,
        "tools": [st["tool_name"] for st in steps_def],
        "intent": intent_val,
        "observed_utc_hours": observed_hours,
        "sample_execution_ids": [str(ex.id) for ex in executions[:10]],
    }


class WorkflowPatternDetector:
    """Detect genuine recurring tool sequences and routines from AutomationExecution history."""

    def __init__(self, *, event_manager: EventManager | None = None) -> None:
        self._events = event_manager

    def detect_and_sync_patterns(
        self,
        db: Session,
        *,
        min_occurrences: int = 2,
        execution_lookback_limit: int = 150,
    ) -> list[WorkflowPattern]:
        """Scan recent terminal executions in bounded batches and upsert recurring WorkflowPattern rows."""
        executions = list(
            db.scalars(
                select(AutomationExecution)
                .options(selectinload(AutomationExecution.steps), selectinload(AutomationExecution.plan))
                .where(
                    AutomationExecution.status.in_(
                        [
                            ExecutionStatus.COMPLETED.value,
                            ExecutionStatus.PARTIALLY_COMPLETED.value,
                            ExecutionStatus.FAILED.value,
                        ]
                    )
                )
                .order_by(AutomationExecution.created_at.desc())
                .limit(execution_lookback_limit)
            ).all()
        )

        grouped: dict[str, list[AutomationExecution]] = defaultdict(list)
        for ex in executions:
            sig = compute_pattern_signature(ex)
            if sig is not None:
                grouped[sig].append(ex)

        detected_or_updated: list[WorkflowPattern] = []
        now = utc_now()

        for sig, runs in grouped.items():
            if len(runs) < max(2, min_occurrences):
                continue

            ordered_runs = sorted(runs, key=lambda r: r.created_at, reverse=True)
            tools = [st.tool_name for st in sorted(ordered_runs[0].steps, key=lambda s: s.sequence)]
            intent_str = ordered_runs[0].plan.intent if ordered_runs[0].plan is not None else None
            ptype = _classify_pattern_type(tools, intent_str)
            name, desc = _build_pattern_name_and_desc(ordered_runs, tools)
            definition = _build_sanitized_workflow_definition(ordered_runs)

            success_count = sum(1 for r in ordered_runs if r.status == ExecutionStatus.COMPLETED.value)
            failure_count = sum(
                1
                for r in ordered_runs
                if r.status in {ExecutionStatus.FAILED.value, ExecutionStatus.BLOCKED.value}
            )
            durations: list[float] = []
            for r in ordered_runs:
                if r.started_at is not None and r.completed_at is not None:
                    durations.append(max(0.0, (r.completed_at - r.started_at).total_seconds() * 1000.0))
            avg_ms = round(sum(durations) / len(durations), 2) if durations else None
            last_exec_at: datetime | None = ordered_runs[0].completed_at or ordered_runs[0].created_at

            existing = db.scalar(
                select(WorkflowPattern).where(WorkflowPattern.pattern_signature == sig)
            )
            if existing is None:
                pattern = WorkflowPattern(
                    name=name,
                    description=desc,
                    pattern_type=ptype.value,
                    pattern_signature=sig,
                    workflow_definition=definition,
                    execution_count=len(ordered_runs),
                    success_count=success_count,
                    failure_count=failure_count,
                    avg_duration_ms=avg_ms,
                    last_execution_id=ordered_runs[0].id,
                    last_executed_at=last_exec_at,
                )
                db.add(pattern)
                db.flush()
                detected_or_updated.append(pattern)
                if self._events is not None:
                    self._events.publish_sync(
                        EventType.WORKFLOW_PATTERN_DETECTED,
                        {
                            "pattern_id": str(pattern.id),
                            "pattern_type": pattern.pattern_type,
                            "execution_count": pattern.execution_count,
                            "tools": tools,
                            "detected_at": now.isoformat(),
                        },
                    )
            else:
                existing.workflow_definition = definition
                existing.execution_count = len(ordered_runs)
                existing.success_count = success_count
                existing.failure_count = failure_count
                existing.avg_duration_ms = avg_ms
                existing.last_execution_id = ordered_runs[0].id
                existing.last_executed_at = last_exec_at
                existing.updated_at = now
                detected_or_updated.append(existing)

        db.commit()
        return detected_or_updated
