"""Concrete read-only adapters bridging ToolRegistry and PermissionManager into AI orchestration."""

from pathlib import Path
from typing import Any

from app.ai.orchestration.ports import SecurityStepEvaluation
from app.ai.orchestration.schemas import ToolSummaryForAI
from app.core.constants import OrchestrationIntent, RiskLevel, ToolCategory
from app.memory.memory_manager import MemoryManager
from app.security.permission_manager import PermissionManager
from app.tools.base.tool_context import ToolContext
from app.tools.registry import ToolRegistry
from app.workflow_intelligence.workflow_analyzer import WorkflowAnalyzer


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


class MemoryContextPortAdapter:
    """Read-only adapter retrieving bounded approved memories via MemoryManager."""

    def __init__(self, memory_manager: MemoryManager) -> None:
        self._memory = memory_manager

    def get_relevant_memories(
        self,
        db: Any,
        *,
        query: str,
        intent: OrchestrationIntent | None = None,
    ) -> list[dict[str, Any]]:
        package = self._memory.build_orchestration_context(db, query=query, intent=intent)
        return [
            {
                "category": item.category.value,
                "title": item.title,
                "content": item.content,
                "source_type": item.source_type.value,
                "importance_score": item.importance_score,
                "untrusted_source": item.source_type.value == "integration",
            }
            for item in package.items
        ]


class WorkflowContextPortAdapter:
    """Read-only adapter retrieving relevant reusable workflows & patterns."""

    def __init__(self, workflow_analyzer: WorkflowAnalyzer) -> None:
        self._analyzer = workflow_analyzer

    def get_relevant_workflows(
        self,
        db: Any,
        *,
        query: str,
    ) -> list[dict[str, Any]]:
        hints = self._analyzer.build_context_hints(db, query=query, limit=4)
        return [hint.model_dump(mode="json") for hint in hints]
