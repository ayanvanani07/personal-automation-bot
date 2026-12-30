"""Grounded optimization and automation opportunity evaluator over real WorkflowPatterns."""

from dataclasses import dataclass
from typing import Any

from app.core.constants import (
    WorkflowFeedbackRating,
    WorkflowRecommendationType,
)
from app.models.workflow_intelligence import WorkflowFeedback, WorkflowPattern


@dataclass(frozen=True, slots=True)
class RecommendationProposal:
    """Evidence-backed workflow suggestion awaiting persistence & deduplication."""

    pattern_id: Any
    recommendation_type: WorkflowRecommendationType
    recommendation_key: str
    title: str
    reason: str
    estimated_benefit: str
    suggested_definition: dict[str, Any]


class WorkflowOptimizer:
    """Derive evidence-backed reusable, scheduled, or reliability recommendations."""

    def evaluate_pattern(
        self,
        pattern: WorkflowPattern,
        *,
        feedback_entries: list[WorkflowFeedback] | None = None,
    ) -> list[RecommendationProposal]:
        proposals: list[RecommendationProposal] = []
        defn = pattern.workflow_definition or {}
        tools = [str(t) for t in (defn.get("tools") or [])]
        steps = list(defn.get("steps") or [])
        if not steps or pattern.execution_count < 2:
            return proposals

        feedback_list = feedback_entries or []
        negative_feedback = sum(
            1
            for fb in feedback_list
            if fb.user_rating in {WorkflowFeedbackRating.NOT_USEFUL.value}
        )
        # Respect user feedback indicating a pattern is not useful
        if negative_feedback >= 2 and pattern.workflow_id is None:
            return proposals

        success_rate = round(
            (pattern.success_count / max(1, pattern.execution_count)) * 100.0,
            1,
        )

        # 1. Suggest saving a verified repeated pattern as a reusable Workflow
        if pattern.workflow_id is None and pattern.success_count >= 2:
            proposals.append(
                RecommendationProposal(
                    pattern_id=pattern.id,
                    recommendation_type=WorkflowRecommendationType.REUSABLE_WORKFLOW,
                    recommendation_key=f"reusable::{pattern.id}",
                    title=f"Save '{pattern.name}' as a reusable workflow",
                    reason=(
                        f"Executed {pattern.execution_count} times ({pattern.success_count} succeeded, "
                        f"{success_rate}% success rate) across {len(steps)} step(s): "
                        f"{', '.join(tools)}."
                    ),
                    estimated_benefit=(
                        f"Standardizes {len(steps)} repeated step(s); average observed runtime "
                        f"{pattern.avg_duration_ms:.0f}ms."
                        if pattern.avg_duration_ms is not None
                        else f"Replaces manual setup across {len(steps)} repeated step(s)."
                    ),
                    suggested_definition={
                        "pattern_id": str(pattern.id),
                        "name": pattern.name,
                        "tools": tools,
                        "steps": steps,
                    },
                )
            )

        # 2. Suggest scheduling if a calendar/inbox/maintenance/integration routine runs repeatedly
        routine_tools = {
            "calendar_list_events",
            "gmail_list_messages",
            "filesystem_organizer",
            "filesystem_inspector",
            "github_list_issues",
            "github_list_pull_requests",
            "system_info",
        }
        observed_hours = [int(h) for h in (defn.get("observed_utc_hours") or [])]
        if (
            pattern.success_count >= 2
            and any(t in routine_tools for t in tools)
            and len(observed_hours) <= 2
        ):
            target_hour = observed_hours[0] if observed_hours else 9
            proposals.append(
                RecommendationProposal(
                    pattern_id=pattern.id,
                    recommendation_type=WorkflowRecommendationType.SCHEDULED_WORKFLOW,
                    recommendation_key=f"schedule::{pattern.id}",
                    title=f"Schedule recurring '{pattern.name}' workflow",
                    reason=(
                        f"This routine ran {pattern.execution_count} times cleanly "
                        f"around {target_hour:02d}:00 UTC ({success_rate}% success)."
                    ),
                    estimated_benefit=(
                        f"Saves manual triggers on recurring {tools[0]} checks; ready for Scheduler "
                        f"with cron '0 {target_hour} * * *'."
                    ),
                    suggested_definition={
                        "pattern_id": str(pattern.id),
                        "name": f"Scheduled {pattern.name}"[:150],
                        "suggested_cron": f"0 {target_hour} * * *",
                        "tools": tools,
                        "steps": steps,
                    },
                )
            )

        # 3. Surface grounded reliability / improvement notice when failures recur or user requested improvements
        needs_imp_count = sum(
            1
            for fb in feedback_list
            if fb.user_rating in {
                WorkflowFeedbackRating.NEEDS_IMPROVEMENT.value,
                WorkflowFeedbackRating.FAILED.value,
            }
        )
        if pattern.failure_count >= 2 or needs_imp_count >= 1:
            proposals.append(
                RecommendationProposal(
                    pattern_id=pattern.id,
                    recommendation_type=WorkflowRecommendationType.OPTIMIZATION,
                    recommendation_key=f"optimization::{pattern.id}",
                    title=f"Review reliability of '{pattern.name}'",
                    reason=(
                        f"Recorded {pattern.failure_count} failed execution(s) out of "
                        f"{pattern.execution_count} total runs"
                        + (
                            f" and {needs_imp_count} user improvement note(s)."
                            if needs_imp_count
                            else "."
                        )
                    ),
                    estimated_benefit=(
                        f"Addressing recurring step failures could recover {pattern.failure_count} "
                        "previously failed run(s)."
                    ),
                    suggested_definition={
                        "pattern_id": str(pattern.id),
                        "tools": tools,
                        "failure_count": pattern.failure_count,
                        "execution_count": pattern.execution_count,
                    },
                )
            )

        return proposals
