"""User-facing assistant response generator enforcing truthful non-execution wording."""

from app.ai.orchestration.schemas import (
    AIPlanResponse,
    IntentClassificationResult,
)
from app.core.constants import AIPlanStatus, OrchestrationIntent


class ResponseGenerator:
    """Produce concise, transparent explanations for chat replies, plans, and clarifications."""

    def format_clarification_reply(
        self,
        *,
        question: str,
        summary: str | None = None,
    ) -> str:
        prefix = f"{summary.strip()} " if summary and summary.strip() else ""
        return f"{prefix}{question.strip()}"

    def format_future_capability_reply(self, intent: OrchestrationIntent) -> str:
        label_map = {
            OrchestrationIntent.BROWSER_TASK: "browser automation",
            OrchestrationIntent.OPEN_APPLICATION: "Windows application control",
            OrchestrationIntent.EMAIL_TASK: "Gmail integration",
            OrchestrationIntent.CALENDAR_TASK: "Google Calendar integration",
            OrchestrationIntent.GITHUB_TASK: "GitHub integration",
            OrchestrationIntent.REMINDER_TASK: "recurring scheduler workflows (/api/v1/schedules/propose)",
            OrchestrationIntent.UNSUPPORTED_REQUEST: "this requested action",
        }
        capability = label_map.get(intent, intent.value.lower().replace("_", " "))
        return (
            f"I classified your request as {intent.value}, which requires {capability}. "
            "No execution tools are enabled for that capability in the current phase, so no tool steps were planned or run. "
            "Currently registered inspection and workspace planning tools cover local files, directories, system telemetry, and processes."
        )

    def format_plan_reply(
        self,
        *,
        plan: AIPlanResponse,
        classification: IntentClassificationResult,
    ) -> str:
        if plan.requires_clarification and plan.clarification_question:
            return self.format_clarification_reply(
                question=plan.clarification_question,
                summary=plan.summary,
            )

        if plan.status == AIPlanStatus.BLOCKED:
            blocked_summary = "; ".join(plan.validation_errors or []) or "Security policy denied one or more proposed steps."
            return (
                f"Proposed plan '{plan.summary}' was blocked by security policy and cannot be executed: "
                f"{blocked_summary}"
            )

        if not plan.steps:
            return plan.user_explanation

        step_count = len(plan.steps)
        approval_count = sum(1 for step in plan.steps if step.requires_approval)
        note = (
            f" {approval_count} step(s) involve HIGH/CRITICAL risk and will require explicit user approval before execution in a future phase."
            if approval_count > 0
            else " All proposed steps passed server-side schema and policy checks."
        )
        return (
            f"{plan.user_explanation} "
            f"(Validated {step_count}-step plan for intent {classification.intent.value}; no actions have been executed.{note})"
        )
