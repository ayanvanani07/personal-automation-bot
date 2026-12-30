"""Pre-execution and per-step security/schema revalidation engine."""

from collections import deque
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.automation.exceptions import ExecutionError
from app.automation.execution_context import extract_declared_output_references
from app.core.constants import (
    AIPlanStatus,
    ExecutionErrorCode,
    PolicyDecision,
    RiskLevel,
)
from app.core.exceptions import DomainValidationError, NotFoundError
from app.models.ai_plan import AIPlan, AIPlanStep
from app.security.permission_manager import PermissionManager
from app.tools.base.tool_context import ToolContext
from app.tools.registry import ToolRegistry

_DESTRUCTIVE_ACTIONS: dict[str, frozenset[str]] = {
    "file_writer": frozenset({"overwrite"}),
    "file_manager": frozenset({"delete", "move", "copy"}),
    "directory_manager": frozenset({"delete"}),
    "process_manager": frozenset({"terminate"}),
    "windows_windows": frozenset({"close"}),
    "windows_input": frozenset({"type_text", "press_key", "shortcut", "move_cursor", "click", "scroll"}),
}


def is_step_destructive(
    tool_name: str,
    parameters: dict[str, Any],
    *,
    risk_level: RiskLevel,
) -> bool:
    """Return True when a step mutates/deletes existing data or is HIGH/CRITICAL risk."""
    if risk_level in {RiskLevel.HIGH, RiskLevel.CRITICAL}:
        return True
    if tool_name in {
        "filesystem_organizer",
        "windows_input",
        "browser_download",
        "gmail_send_message",
        "gmail_trash_message",
        "calendar_create_event",
        "calendar_update_event",
        "calendar_delete_event",
        "github_create_issue",
        "github_update_issue",
        "github_add_issue_comment",
        "github_create_pr_review",
        "github_merge_pull_request",
    }:
        return True
    if tool_name in {"browser_click", "browser_press_key"} and bool(parameters.get("submit", False)):
        return True
    action = str(parameters.get("action") or parameters.get("mode") or "").strip().lower()
    if tool_name in _DESTRUCTIVE_ACTIONS and action in _DESTRUCTIVE_ACTIONS[tool_name]:
        return True
    return tool_name == "file_writer" and action in {"create", "append", "overwrite"}


class ExecutionValidator:
    """Deterministically verify plan eligibility, DAG dependencies, schemas, and policies."""

    def __init__(
        self,
        *,
        tool_registry: ToolRegistry,
        permission_manager: PermissionManager,
        allowed_roots: tuple[Path, ...],
    ) -> None:
        self._registry = tool_registry
        self._permissions = permission_manager
        self._allowed_roots = allowed_roots

    def validate_plan_for_execution(self, db: Session, plan: AIPlan) -> list[dict[str, Any]]:
        """Validate a persisted AIPlan and return per-step security evaluations."""
        if plan.status in {
            AIPlanStatus.BLOCKED.value,
            AIPlanStatus.VALIDATION_FAILED.value,
            AIPlanStatus.CANCELLED.value,
        } or not plan.is_validated:
            raise ExecutionError(
                ExecutionErrorCode.PLAN_NOT_VALIDATED,
                f"Plan '{plan.id}' with status '{plan.status}' is not eligible for execution.",
                details={"plan_id": str(plan.id), "status": plan.status},
            )

        if not plan.steps:
            raise ExecutionError(
                ExecutionErrorCode.PLAN_NOT_VALIDATED,
                f"Plan '{plan.id}' contains zero executable steps.",
                details={"plan_id": str(plan.id)},
            )

        self._validate_dag_and_refs(plan.steps)

        step_assessments: list[dict[str, Any]] = []
        for plan_step in plan.steps:
            assessment = self.revalidate_step(
                db,
                tool_name=plan_step.tool_name,
                parameters=dict(plan_step.parameters or {}),
                allow_output_refs=True,
            )
            step_assessments.append(assessment)
        return step_assessments

    def _validate_dag_and_refs(self, steps: list[AIPlanStep]) -> None:
        step_ids = [step.step_id for step in steps]
        known = set(step_ids)
        if len(step_ids) != len(known):
            raise ExecutionError(
                ExecutionErrorCode.PLAN_NOT_VALIDATED,
                "Plan contains duplicate step identifiers.",
            )

        in_degree: dict[str, int] = {sid: 0 for sid in step_ids}
        dependents: dict[str, list[str]] = {sid: [] for sid in step_ids}

        for step in steps:
            declared_deps = [str(dep) for dep in (step.depends_on or [])]
            for dep in declared_deps:
                if dep == step.step_id or dep not in known:
                    raise ExecutionError(
                        ExecutionErrorCode.DEPENDENCY_FAILED,
                        f"Step '{step.step_id}' has invalid dependency '{dep}'.",
                        details={"step_id": step.step_id, "dependency": dep},
                    )
                dependents[dep].append(step.step_id)
                in_degree[step.step_id] += 1

            refs = extract_declared_output_references(step.parameters or {})
            declared_set = set(declared_deps)
            for ref_step_id, attr_path in refs:
                if ref_step_id not in declared_set:
                    raise ExecutionError(
                        ExecutionErrorCode.DEPENDENCY_FAILED,
                        f"Step '{step.step_id}' references undeclared output '{ref_step_id}.{attr_path}'.",
                        details={"step_id": step.step_id, "reference": f"{ref_step_id}.{attr_path}"},
                    )

        queue: deque[str] = deque(sid for sid, deg in in_degree.items() if deg == 0)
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
                "Plan contains circular step dependencies.",
            )

    def revalidate_step(
        self,
        db: Session,
        *,
        tool_name: str,
        parameters: dict[str, Any],
        allow_output_refs: bool = False,
    ) -> dict[str, Any]:
        """Revalidate tool existence, enablement, parameter schema, and policy without trusting AI."""
        try:
            tool = self._registry.get(tool_name)
        except NotFoundError as exc:
            raise ExecutionError(
                ExecutionErrorCode.TOOL_NOT_FOUND,
                f"Registered tool '{tool_name}' was not found.",
                details={"tool_name": tool_name},
            ) from exc

        record = self._registry.get_record(db, tool_name)
        if not record.enabled:
            raise ExecutionError(
                ExecutionErrorCode.TOOL_DISABLED,
                f"Tool '{tool_name}' is disabled.",
                details={"tool_name": tool_name},
            )

        schema_props = tool.definition.parameters_schema.get("properties", {})
        allowed_keys = set(schema_props.keys()) if isinstance(schema_props, dict) else set()
        unexpected = sorted(set(parameters.keys()) - allowed_keys)
        if unexpected:
            raise ExecutionError(
                ExecutionErrorCode.PARAMETER_VALIDATION_FAILED,
                f"Unsupported parameter(s) {unexpected} for tool '{tool_name}'.",
                details={"tool_name": tool_name, "unexpected_keys": unexpected},
            )

        required_keys = tool.definition.parameters_schema.get("required", [])
        missing = [req for req in required_keys if req not in parameters]
        if missing:
            raise ExecutionError(
                ExecutionErrorCode.PARAMETER_VALIDATION_FAILED,
                f"Missing required parameter(s) {missing} for tool '{tool_name}'.",
                details={"tool_name": tool_name, "missing_keys": missing},
            )

        refs = extract_declared_output_references(parameters)
        if refs and not allow_output_refs:
            raise ExecutionError(
                ExecutionErrorCode.PARAMETER_VALIDATION_FAILED,
                f"Unresolved output reference remaining in parameters for '{tool_name}'.",
                details={"tool_name": tool_name},
            )

        normalized_params = dict(parameters)
        if not refs:
            try:
                normalized_params = tool.validate_parameters(parameters)
            except DomainValidationError as exc:
                raise ExecutionError(
                    ExecutionErrorCode.PARAMETER_VALIDATION_FAILED,
                    f"Parameter validation failed for '{tool_name}': {exc.message}",
                    details={"tool_name": tool_name},
                ) from exc

        context = ToolContext(allowed_roots=self._allowed_roots, dry_run=True)
        target = tool.resolve_target(normalized_params, context)

        # If string path currently holds a dynamic {{step.data...}} placeholder, defer concrete
        # path confinement evaluation until StepExecutor resolves final parameters!
        if refs:
            return {
                "tool_name": tool.definition.name,
                "parameters": normalized_params,
                "target": target,
                "risk_level": tool.definition.default_risk,
                "policy_decision": PolicyDecision.REQUIRE_APPROVAL
                if tool.definition.requires_approval_by_default
                else PolicyDecision.ALLOW,
                "requires_approval": bool(tool.definition.requires_approval_by_default),
                "is_destructive": is_step_destructive(
                    tool.definition.name,
                    normalized_params,
                    risk_level=tool.definition.default_risk,
                ),
                "reason": "Deferred concrete path/policy verification until prerequisite outputs resolve.",
            }

        check = self._permissions.check_tool_execution(
            db=None,
            tool_name=tool.definition.name,
            tool_enabled=record.enabled,
            category=tool.definition.category,
            default_risk=tool.definition.default_risk,
            parameters=normalized_params,
            target=target,
            allowed_roots=self._allowed_roots,
            approval_id=None,
            dry_run=True,
            consume_approval=False,
        )
        decision = check.evaluation.decision
        if decision == PolicyDecision.DENY:
            raise ExecutionError(
                ExecutionErrorCode.POLICY_BLOCKED,
                check.evaluation.reason,
                details={
                    "tool_name": tool.definition.name,
                    "risk_level": check.evaluation.risk.level.value,
                },
            )

        risk_level = check.evaluation.risk.level
        return {
            "tool_name": tool.definition.name,
            "parameters": normalized_params,
            "target": target,
            "risk_level": risk_level,
            "policy_decision": decision,
            "requires_approval": check.requires_approval,
            "is_destructive": is_step_destructive(
                tool.definition.name,
                normalized_params,
                risk_level=risk_level,
            ),
            "reason": check.evaluation.reason,
        }
