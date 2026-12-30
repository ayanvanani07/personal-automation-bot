"""Concrete read-only adapters bridging ToolRegistry and PermissionManager into AI orchestration."""

from pathlib import Path
from typing import Any

from app.ai.orchestration.ports import SecurityStepEvaluation
from app.ai.orchestration.schemas import ToolSummaryForAI
from app.core.constants import RiskLevel, ToolCategory
from app.security.permission_manager import PermissionManager
from app.tools.base.tool_context import ToolContext
from app.tools.registry import ToolRegistry


class RegistryToolCatalogAdapter:
    """Read-only adapter exposing static definitions and parameter checks from ToolRegistry."""

    def __init__(self, tool_registry: ToolRegistry) -> None:
        self._registry = tool_registry

    def list_static_tools(self) -> list[ToolSummaryForAI]:
        return [
            ToolSummaryForAI(
                name=tool.definition.name,
                description=tool.definition.description,
                category=ToolCategory(tool.definition.category),
                enabled=True,
                default_risk=tool.definition.default_risk,
                requires_approval_by_default=tool.definition.requires_approval_by_default,
                parameters_schema=dict(tool.definition.parameters_schema),
            )
            for tool in self._registry.list_tools()
        ]

    def get_static_tool(self, tool_name: str) -> ToolSummaryForAI:
        tool = self._registry.get(tool_name)
        defn = tool.definition
        return ToolSummaryForAI(
            name=defn.name,
            description=defn.description,
            category=ToolCategory(defn.category),
            enabled=True,
            default_risk=defn.default_risk,
            requires_approval_by_default=defn.requires_approval_by_default,
            parameters_schema=dict(defn.parameters_schema),
        )

    def validate_parameters_and_target(
        self,
        tool_name: str,
        parameters: dict[str, Any],
        allowed_roots: tuple[Path, ...],
    ) -> tuple[dict[str, Any], str]:
        tool = self._registry.get(tool_name)
        normalized = tool.validate_parameters(parameters)
        context = ToolContext(allowed_roots=allowed_roots, dry_run=True)
        target = tool.resolve_target(normalized, context)
        return normalized, target


class PermissionSecurityEvaluator:
    """Read-only adapter evaluating step risk and policy without consuming or issuing execution auth."""

    def __init__(self, permission_manager: PermissionManager) -> None:
        self._permissions = permission_manager

    def evaluate_step_policy(
        self,
        *,
        tool_name: str,
        tool_enabled: bool,
        category: ToolCategory,
        default_risk: RiskLevel,
        parameters: dict[str, Any],
        target: str,
        allowed_roots: tuple[Path, ...],
    ) -> SecurityStepEvaluation:
        result = self._permissions.check_tool_execution(
            db=None,
            tool_name=tool_name,
            tool_enabled=tool_enabled,
            category=category,
            default_risk=default_risk,
            parameters=parameters,
            target=target,
            allowed_roots=allowed_roots,
            approval_id=None,
            dry_run=True,
            consume_approval=False,
        )
        return SecurityStepEvaluation(
            risk_level=result.evaluation.risk.level,
            policy_decision=result.evaluation.decision,
            requires_approval=result.requires_approval,
            reason=result.evaluation.reason,
        )
