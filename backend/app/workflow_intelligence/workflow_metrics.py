"""Execution statistics, tool frequencies, and recurring failure metrics from real DB runs."""

from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import (
    ExecutionStatus,
    ExecutionStepStatus,
    WorkflowRecommendationStatus,
)
from app.models.automation_execution import (
    AutomationExecution,
    AutomationExecutionStep,
)
from app.models.workflow import Workflow
from app.models.workflow_intelligence import (
    WorkflowFeedback,
    WorkflowPattern,
    WorkflowRecommendation,
)
from app.workflow_intelligence.schemas import ToolUsageMetric, WorkflowAnalyticsResponse


class WorkflowMetricsService:
    """Compute truthful analytics strictly from AutomationExecution, Steps, Patterns, and Feedback."""

    def compute_analytics(self, db: Session, *, recent_executions_limit: int = 200) -> WorkflowAnalyticsResponse:
        executions = list(
            db.scalars(
                select(AutomationExecution)
                .order_by(AutomationExecution.created_at.desc())
                .limit(recent_executions_limit)
            ).all()
        )
        total_execs = int(db.scalar(select(func.count()).select_from(AutomationExecution)) or 0)
        completed_execs = sum(
            1 for e in executions if e.status == ExecutionStatus.COMPLETED.value
        )
        partial_execs = sum(
            1 for e in executions if e.status == ExecutionStatus.PARTIALLY_COMPLETED.value
        )
        failed_execs = sum(
            1
            for e in executions
            if e.status in {ExecutionStatus.FAILED.value, ExecutionStatus.BLOCKED.value}
        )
        finished_count = completed_execs + partial_execs + failed_execs
        overall_rate = (
            round(completed_execs / finished_count, 3) if finished_count > 0 else 0.0
        )

        durations: list[float] = []
        for ex in executions:
            if ex.started_at is not None and ex.completed_at is not None:
                durations.append(
                    max(0.0, (ex.completed_at - ex.started_at).total_seconds() * 1000.0)
                )
        avg_duration = round(sum(durations) / len(durations), 2) if durations else None

        steps = list(
            db.scalars(
                select(AutomationExecutionStep)
                .order_by(AutomationExecutionStep.created_at.desc())
                .limit(1000)
            ).all()
        )
        by_tool: dict[str, dict[str, object]] = defaultdict(
            lambda: {"total": 0, "ok": 0, "fail": 0, "durations": [], "latest_error": None}
        )
        for st in steps:
            bucket = by_tool[st.tool_name]
            bucket["total"] = int(bucket["total"]) + 1  # type: ignore[arg-type]
            if st.status == ExecutionStepStatus.SUCCEEDED.value:
                bucket["ok"] = int(bucket["ok"]) + 1  # type: ignore[arg-type]
            elif st.status in {
                ExecutionStepStatus.FAILED.value,
                ExecutionStepStatus.BLOCKED.value,
            }:
                bucket["fail"] = int(bucket["fail"]) + 1  # type: ignore[arg-type]
                if not bucket["latest_error"] and st.error_message:
                    bucket["latest_error"] = st.error_message[:300]
            if st.duration_ms is not None:
                bucket["durations"].append(float(st.duration_ms))  # type: ignore[union-attr]

        tool_metrics: list[ToolUsageMetric] = []
        for tool_name, info in by_tool.items():
            t_runs = int(info["total"])  # type: ignore[arg-type]
            ok_runs = int(info["ok"])  # type: ignore[arg-type]
            fail_runs = int(info["fail"])  # type: ignore[arg-type]
            d_list: list[float] = info["durations"]  # type: ignore[assignment]
            tool_metrics.append(
                ToolUsageMetric(
                    tool_name=tool_name,
                    total_runs=t_runs,
                    succeeded_runs=ok_runs,
                    failed_runs=fail_runs,
                    success_rate=round(ok_runs / max(1, ok_runs + fail_runs), 3),
                    avg_duration_ms=round(sum(d_list) / len(d_list), 2) if d_list else None,
                    latest_error=info["latest_error"],  # type: ignore[arg-type]
                )
            )

        top_tools = sorted(tool_metrics, key=lambda m: (m.total_runs, m.succeeded_runs), reverse=True)[:10]
        recurring_failures = [
            m for m in sorted(tool_metrics, key=lambda m: m.failed_runs, reverse=True) if m.failed_runs >= 1
        ][:10]

        total_patterns = int(db.scalar(select(func.count()).select_from(WorkflowPattern)) or 0)
        total_workflows = int(db.scalar(select(func.count()).select_from(Workflow)) or 0)
        enabled_workflows = int(
            db.scalar(select(func.count()).select_from(Workflow).where(Workflow.enabled.is_(True))) or 0
        )
        pending_recs = int(
            db.scalar(
                select(func.count())
                .select_from(WorkflowRecommendation)
                .where(WorkflowRecommendation.status == WorkflowRecommendationStatus.PENDING.value)
            )
            or 0
        )
        feedback_rows = list(db.scalars(select(WorkflowFeedback)).all())
        fb_breakdown: dict[str, int] = defaultdict(int)
        for fb in feedback_rows:
            fb_breakdown[fb.user_rating] += 1

        return WorkflowAnalyticsResponse(
            total_executions=total_execs,
            completed_executions=completed_execs,
            failed_executions=failed_execs,
            partially_completed_executions=partial_execs,
            overall_success_rate=overall_rate,
            avg_execution_duration_ms=avg_duration,
            total_patterns_detected=total_patterns,
            total_reusable_workflows=total_workflows,
            enabled_reusable_workflows=enabled_workflows,
            pending_recommendations_count=pending_recs,
            feedback_count=len(feedback_rows),
            feedback_breakdown=dict(fb_breakdown),
            top_tools=top_tools,
            recurring_failures=recurring_failures,
        )
