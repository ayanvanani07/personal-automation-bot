"""Read-only architectural ports decoupling AI orchestration from tools and security internals."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.ai.orchestration.schemas import ToolSummaryForAI
from app.core.constants import (
    OrchestrationIntent,
    PolicyDecision,
    RiskLevel,
    ToolCategory,
)


@dataclass(frozen=True, slots=True)
class SecurityStepEvaluation:
    """Authoritative server-computed risk and policy result for a single proposed step."""

    risk_level: RiskLevel
    policy_decision: PolicyDecision
    requires_approval: bool
    reason: str


class ToolCatalogPort(Protocol):
    """Read-only port providing registered tool definitions and parameter validation."""

    def list_static_tools(self) -> list[ToolSummaryForAI]: ...

    def get_static_tool(self, tool_name: str) -> ToolSummaryForAI: ...

    def validate_parameters_and_target(
        self,
        tool_name: str,
        parameters: dict[str, Any],
        allowed_roots: tuple[Path, ...],
    ) -> tuple[dict[str, Any], str]: ...


class SecurityEvaluationPort(Protocol):
    """Read-only policy and risk evaluation port (never issues execution authorizations)."""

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
    ) -> SecurityStepEvaluation: ...


class MemoryContextPort(Protocol):
    """Read-only port retrieving bounded, approved, sanitized memories for AI context."""

    def get_relevant_memories(
        self,
        db: Any,
        *,
        query: str,
        intent: OrchestrationIntent | None = None,
    ) -> list[dict[str, Any]]: ...


class WorkflowContextPort(Protocol):
    """Read-only port retrieving relevant reusable workflows and detected patterns."""

    def get_relevant_workflows(
        self,
        db: Any,
        *,
        query: str,
    ) -> list[dict[str, Any]]: ...
