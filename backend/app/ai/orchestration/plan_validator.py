"""Deterministic server-side plan validator and security policy enforcer."""

import json
import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.orchestration.exceptions import AIOrchestrationError
from app.ai.orchestration.ports import SecurityEvaluationPort, ToolCatalogPort
from app.ai.orchestration.schemas import AIPlanProposal, ValidatedPlanStep
from app.core.constants import (
    AIPlanStatus,
    OrchestrationErrorCode,
    PolicyDecision,
)
from app.core.exceptions import DomainValidationError, NotFoundError
from app.models.tool import Tool

MAX_PLAN_STEPS = 12
MAX_PLAN_JSON_BYTES = 32_768
_STEP_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
_OUTPUT_REF_RE = re.compile(r"^\{\{\s*([a-zA-Z0-9_-]+)\.([a-zA-Z0-9_.]+)\s*\}\}$")
_PLACEHOLDER_UUID = "00000000-0000-4000-8000-000000000000"


@dataclass(frozen=True)
class PlanValidationOutcome:
    """Authoritative server validation report over a proposed AI plan."""

    status: AIPlanStatus
    is_validated: bool
    has_approval_required_steps: bool
    has_blocked_steps: bool
    steps: list[ValidatedPlanStep] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class PlanValidator:
    """Validate schemas, parameters, DAG dependencies, risk, and policy decisions."""

    def __init__(
        self,
        *,
        tool_catalog: ToolCatalogPort,
        security_evaluator: SecurityEvaluationPort,
        allowed_roots: tuple[Path, ...],
    ) -> None:
        self._catalog = tool_catalog
        self._security = security_evaluator
        self._allowed_roots = allowed_roots

    def _validate_dependencies_acyclic(
        self,
        step_ids: list[str],
        deps_by_step: dict[str, list[str]],
    ) -> None:
        known = set(step_ids)
        in_degree: dict[str, int] = {sid: 0 for sid in step_ids}
        dependents: dict[str, list[str]] = {sid: [] for sid in step_ids}

        for sid in step_ids:
            seen_deps: set[str] = set()
            for dep in deps_by_step[sid]:
                if dep == sid:
                    raise AIOrchestrationError(
                        OrchestrationErrorCode.INVALID_PLAN_DEPENDENCY,
                        f"Plan step '{sid}' cannot depend on itself.",
                        details={"step_id": sid},
                    )
                if dep not in known:
                    raise AIOrchestrationError(
                        OrchestrationErrorCode.INVALID_PLAN_DEPENDENCY,
                        f"Plan step '{sid}' depends on unknown step '{dep}'.",
                        details={"step_id": sid, "missing_dependency": dep},
                    )
                if dep not in seen_deps:
                    seen_deps.add(dep)
                    dependents[dep].append(sid)
                    in_degree[sid] += 1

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
            raise AIOrchestrationError(
                OrchestrationErrorCode.INVALID_PLAN_DEPENDENCY,
                "Plan contains circular step dependencies.",
            )

    def _load_tool_enabled_map(self, db: Session) -> dict[str, bool]:
        rows = list(db.scalars(select(Tool)).all())
        return {row.name: bool(row.enabled) for row in rows}

    def validate(self, db: Session, proposal: AIPlanProposal) -> PlanValidationOutcome:
        """Strictly validate a proposed AI plan and recalculate security classifications."""
        if len(proposal.steps) > MAX_PLAN_STEPS:
            raise AIOrchestrationError(
                OrchestrationErrorCode.PLAN_TOO_LARGE,
                f"Proposed plan contains {len(proposal.steps)} steps; maximum allowed is {MAX_PLAN_STEPS}.",
                details={"step_count": len(proposal.steps), "max_steps": MAX_PLAN_STEPS},
            )

        serialized_bytes = len(
            json.dumps([step.model_dump(mode="json") for step in proposal.steps], default=str).encode(
                "utf-8"
            )
        )
        if serialized_bytes > MAX_PLAN_JSON_BYTES:
            raise AIOrchestrationError(
                OrchestrationErrorCode.PLAN_TOO_LARGE,
                f"Proposed plan payload exceeds {MAX_PLAN_JSON_BYTES} bytes limit.",
                details={"bytes": serialized_bytes, "max_bytes": MAX_PLAN_JSON_BYTES},
            )

        if proposal.requires_clarification:
            return PlanValidationOutcome(
                status=AIPlanStatus.CLARIFICATION_REQUIRED,
                is_validated=False,
                has_approval_required_steps=False,
                has_blocked_steps=False,
                steps=[],
                errors=[],
            )

        step_ids: list[str] = []
        seen_ids: set[str] = set()
        deps_by_step: dict[str, list[str]] = {}
        for step in proposal.steps:
            sid = step.step_id.strip()
            if not _STEP_ID_RE.match(sid):
                raise AIOrchestrationError(
                    OrchestrationErrorCode.PLAN_VALIDATION_FAILED,
                    f"Invalid step_id '{step.step_id}'. Step identifiers must be alphanumeric/underscore/hyphen.",
                    details={"step_id": step.step_id},
                )
            if sid in seen_ids:
                raise AIOrchestrationError(
                    OrchestrationErrorCode.PLAN_VALIDATION_FAILED,
                    f"Duplicate step_id '{sid}' found in plan.",
                    details={"step_id": sid},
                )
            seen_ids.add(sid)
            step_ids.append(sid)
            deps_by_step[sid] = [dep.strip() for dep in step.depends_on if dep and dep.strip()]

        self._validate_dependencies_acyclic(step_ids, deps_by_step)

        enabled_map = self._load_tool_enabled_map(db)

        validated_steps: list[ValidatedPlanStep] = []
        blocked_errors: list[str] = []
        has_approval = False
        has_blocked = False

        for index, raw_step in enumerate(proposal.steps, start=1):
            tool_name = raw_step.tool_name.strip()
            try:
                tool = self._catalog.get_static_tool(tool_name)
            except NotFoundError as exc:
                raise AIOrchestrationError(
                    OrchestrationErrorCode.UNKNOWN_TOOL,
                    f"Step '{raw_step.step_id}' references unknown tool '{tool_name}'.",
                    details={"step_id": raw_step.step_id, "tool_name": tool_name},
                ) from exc

            is_enabled = enabled_map.get(tool.name, True)
            if not is_enabled:
                raise AIOrchestrationError(
                    OrchestrationErrorCode.TOOL_DISABLED,
                    f"Step '{raw_step.step_id}' targets disabled tool '{tool.name}'.",
                    details={"step_id": raw_step.step_id, "tool_name": tool.name},
                )

            params: Any = raw_step.parameters
            if not isinstance(params, dict):
                raise AIOrchestrationError(
                    OrchestrationErrorCode.INVALID_TOOL_PARAMETERS,
                    f"Step '{raw_step.step_id}' parameters must be a JSON object.",
                    details={"step_id": raw_step.step_id, "tool_name": tool.name},
                )

            schema_props = tool.parameters_schema.get("properties", {})
            allowed_keys = set(schema_props.keys()) if isinstance(schema_props, dict) else set()
            unexpected_keys = sorted(set(params.keys()) - allowed_keys)
            if unexpected_keys:
                raise AIOrchestrationError(
                    OrchestrationErrorCode.INVALID_TOOL_PARAMETERS,
                    f"Step '{raw_step.step_id}' includes unsupported parameter(s) {unexpected_keys} "
                    f"for tool '{tool.name}'.",
                    details={
                        "step_id": raw_step.step_id,
                        "tool_name": tool.name,
                        "unexpected_keys": unexpected_keys,
                    },
                )

            required_keys = tool.parameters_schema.get("required", [])
            missing_keys = [req for req in required_keys if req not in params]
            if missing_keys:
                raise AIOrchestrationError(
                    OrchestrationErrorCode.INVALID_TOOL_PARAMETERS,
                    f"Step '{raw_step.step_id}' is missing required parameter(s) {missing_keys} "
                    f"for tool '{tool.name}'.",
                    details={
                        "step_id": raw_step.step_id,
                        "tool_name": tool.name,
                        "missing_keys": missing_keys,
                    },
                )

            step_dep_set = set(deps_by_step[raw_step.step_id.strip()])
            validation_params = dict(params)
            preserved_session_ref: str | None = None
            raw_session_id = validation_params.get("session_id")
            if isinstance(raw_session_id, str) and "{{" in raw_session_id:
                match = _OUTPUT_REF_RE.fullmatch(raw_session_id.strip())
                if match is None:
                    raise AIOrchestrationError(
                        OrchestrationErrorCode.INVALID_TOOL_PARAMETERS,
                        f"Step '{raw_step.step_id}' has unsupported session_id reference syntax.",
                        details={"step_id": raw_step.step_id, "tool_name": tool.name},
                    )
                ref_step_id, attr_path = match.group(1), match.group(2)
                if any(part.startswith("_") for part in attr_path.split(".")) or ref_step_id not in step_dep_set:
                    raise AIOrchestrationError(
                        OrchestrationErrorCode.INVALID_PLAN_DEPENDENCY,
                        f"Step '{raw_step.step_id}' session_id reference '{raw_session_id}' must refer to a declared dependency.",
                        details={"step_id": raw_step.step_id, "tool_name": tool.name},
                    )
                preserved_session_ref = raw_session_id.strip()
                validation_params["session_id"] = _PLACEHOLDER_UUID

            try:
                normalized_params, target = self._catalog.validate_parameters_and_target(
                    tool.name,
                    validation_params,
                    self._allowed_roots,
                )
            except DomainValidationError as exc:
                raise AIOrchestrationError(
                    OrchestrationErrorCode.INVALID_TOOL_PARAMETERS,
                    f"Invalid parameters on step '{raw_step.step_id}' ({tool.name}): {exc.message}",
                    details={"step_id": raw_step.step_id, "tool_name": tool.name},
                ) from exc

            if preserved_session_ref is not None:
                normalized_params["session_id"] = preserved_session_ref

            eval_result = self._security.evaluate_step_policy(
                tool_name=tool.name,
                tool_enabled=is_enabled,
                category=tool.category,
                default_risk=tool.default_risk,
                parameters=normalized_params,
                target=target,
                allowed_roots=self._allowed_roots,
            )

            decision = eval_result.policy_decision
            computed_risk = eval_result.risk_level
            reason = eval_result.reason

            if decision == PolicyDecision.DENY:
                has_blocked = True
                step_valid_status = "blocked"
                req_approval = False
                blocked_errors.append(f"Step '{raw_step.step_id}' ({tool.name}): {reason}")
            elif decision == PolicyDecision.REQUIRE_APPROVAL:
                has_approval = True
                step_valid_status = "valid"
                req_approval = True
            else:
                step_valid_status = "valid"
                req_approval = False

            validated_steps.append(
                ValidatedPlanStep(
                    step_id=raw_step.step_id.strip(),
                    sequence=index,
                    tool_name=tool.name,
                    description=raw_step.description.strip(),
                    parameters=normalized_params,
                    depends_on=deps_by_step[raw_step.step_id.strip()],
                    risk_level=computed_risk,
                    policy_decision=decision,
                    requires_approval=req_approval,
                    policy_reason=reason,
                    validation_status=step_valid_status,
                )
            )

        if has_blocked:
            plan_status = AIPlanStatus.BLOCKED
            is_valid = False
        elif has_approval:
            plan_status = AIPlanStatus.AWAITING_APPROVAL
            is_valid = True
        else:
            plan_status = AIPlanStatus.VALIDATED
            is_valid = True

        return PlanValidationOutcome(
            status=plan_status,
            is_validated=is_valid,
            has_approval_required_steps=has_approval,
            has_blocked_steps=has_blocked,
            steps=validated_steps,
            errors=blocked_errors,
        )
