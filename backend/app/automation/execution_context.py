"""Scoped execution context and strict dependency-only output reference resolver."""

import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

from app.automation.exceptions import ExecutionError
from app.core.constants import ExecutionErrorCode

# Matches {{step_1.data.field}} or {{step_1.data.files.0.path}} — strictly no eval/exec or dunder access.
_OUTPUT_REF_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_-]+)\.([a-zA-Z0-9_.]+)\s*\}\}")
_ANY_BRACES_RE = re.compile(r"\{\{.*?\}\}")


@dataclass(frozen=True, slots=True)
class SafeExecutionContext:
    """Controlled execution scope passed to step execution and logging layers."""

    execution_id: UUID
    plan_id: UUID
    task_id: UUID
    conversation_id: UUID | None
    request_id: str | None
    allowed_roots: tuple[Path, ...]
    dry_run: bool = False
    cancellation_token: threading.Event = field(default_factory=threading.Event)


def extract_declared_output_references(value: Any) -> list[tuple[str, str]]:
    """Inspect parameters recursively and extract all {{step_id.path}} references."""
    refs: list[tuple[str, str]] = []
    if isinstance(value, str):
        for braces_match in _ANY_BRACES_RE.finditer(value):
            raw_expr = braces_match.group(0)
            parsed = _OUTPUT_REF_RE.fullmatch(raw_expr)
            if parsed is None:
                raise ExecutionError(
                    ExecutionErrorCode.PARAMETER_VALIDATION_FAILED,
                    f"Unsupported or unsafe output reference syntax '{raw_expr}'.",
                    details={"reference": raw_expr},
                )
            ref_step_id, attr_path = parsed.group(1), parsed.group(2)
            parts = attr_path.split(".")
            if any(part.startswith("_") for part in parts):
                raise ExecutionError(
                    ExecutionErrorCode.PARAMETER_VALIDATION_FAILED,
                    f"Private or dunder path traversal is not permitted in reference '{raw_expr}'.",
                    details={"reference": raw_expr},
                )
            refs.append((ref_step_id, attr_path))
    elif isinstance(value, dict):
        for child in value.values():
            refs.extend(extract_declared_output_references(child))
    elif isinstance(value, list):
        for child in value:
            refs.extend(extract_declared_output_references(child))
    return refs


def _lookup_output_path(
    step_outputs: dict[str, dict[str, Any]],
    ref_step_id: str,
    attr_path: str,
) -> Any:
    if ref_step_id not in step_outputs:
        raise ExecutionError(
            ExecutionErrorCode.DEPENDENCY_FAILED,
            f"Referenced dependency step '{ref_step_id}' has no available output.",
            details={"step_id": ref_step_id, "path": attr_path},
        )
    current: Any = step_outputs[ref_step_id]
    for segment in attr_path.split("."):
        if segment.startswith("_"):
            raise ExecutionError(
                ExecutionErrorCode.PARAMETER_VALIDATION_FAILED,
                f"Disallowed segment '{segment}' in output reference.",
            )
        if isinstance(current, dict) and segment in current:
            current = current[segment]
        elif isinstance(current, list) and segment.isdigit():
            idx = int(segment)
            if 0 <= idx < len(current):
                current = current[idx]
            else:
                raise ExecutionError(
                    ExecutionErrorCode.DEPENDENCY_FAILED,
                    f"Output list index '{idx}' out of range for '{ref_step_id}.{attr_path}'.",
                    details={"step_id": ref_step_id, "path": attr_path},
                )
        else:
            raise ExecutionError(
                ExecutionErrorCode.DEPENDENCY_FAILED,
                f"Referenced field '{ref_step_id}.{attr_path}' was missing from prerequisite output.",
                details={"step_id": ref_step_id, "path": attr_path},
            )
    return current


def resolve_step_parameters(
    raw_parameters: dict[str, Any],
    *,
    depends_on: list[str],
    step_outputs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Resolve parameter values strictly against explicitly declared prerequisite outputs."""
    declared = set(depends_on)
    refs = extract_declared_output_references(raw_parameters)
    for ref_step_id, attr_path in refs:
        if ref_step_id not in declared:
            raise ExecutionError(
                ExecutionErrorCode.DEPENDENCY_FAILED,
                f"Parameter references undeclared dependency '{ref_step_id}.{attr_path}'; "
                "only direct declared depends_on steps may provide data.",
                details={"step_id": ref_step_id, "path": attr_path},
            )

    def _resolve_node(node: Any) -> Any:
        if isinstance(node, str):
            exact = _OUTPUT_REF_RE.fullmatch(node.strip())
            if exact is not None:
                return _lookup_output_path(step_outputs, exact.group(1), exact.group(2))

            def _replace(match: re.Match[str]) -> str:
                resolved_val = _lookup_output_path(step_outputs, match.group(1), match.group(2))
                return str(resolved_val)

            return _OUTPUT_REF_RE.sub(_replace, node)
        if isinstance(node, dict):
            return {k: _resolve_node(v) for k, v in node.items()}
        if isinstance(node, list):
            return [_resolve_node(item) for item in node]
        return node

    resolved = _resolve_node(raw_parameters)
    if not isinstance(resolved, dict):
        raise ExecutionError(
            ExecutionErrorCode.PARAMETER_VALIDATION_FAILED,
            "Resolved step parameters must be a JSON object.",
        )
    return resolved
