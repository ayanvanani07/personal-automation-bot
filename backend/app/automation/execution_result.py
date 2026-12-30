"""Bounded, redacted normalization of ToolResult step outputs."""

import json
from typing import Any

from app.core.logging import redact_sensitive_text
from app.core.security import sanitize_payload_for_audit
from app.tools.base.tool_result import ToolResult

MAX_STEP_OUTPUT_BYTES = 32_768


def _redact_strings_recursive(value: Any) -> Any:
    if isinstance(value, str):
        return redact_sensitive_text(value)
    if isinstance(value, dict):
        return {k: _redact_strings_recursive(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_strings_recursive(item) for item in value]
    return value


def sanitize_and_bound_step_output(result: ToolResult) -> dict[str, Any]:
    """Build a sanitized, size-bounded step output dictionary for persistence."""
    sanitized_data = sanitize_payload_for_audit(result.data) if result.data is not None else None
    redacted_data = _redact_strings_recursive(sanitized_data)
    envelope: dict[str, Any] = {
        "success": bool(result.success),
        "tool_name": result.tool_name,
        "message": redact_sensitive_text(result.message),
        "duration_ms": round(float(result.duration_ms), 2),
        "data": redacted_data,
    }
    encoded = json.dumps(envelope, default=str).encode("utf-8")
    if len(encoded) <= MAX_STEP_OUTPUT_BYTES:
        return envelope

    # Shrink oversized data payload cleanly rather than crashing SQLite JSON storage.
    summary_preview = json.dumps(redacted_data, default=str)[:4096]
    return {
        "success": bool(result.success),
        "tool_name": result.tool_name,
        "message": redact_sensitive_text(result.message),
        "duration_ms": round(float(result.duration_ms), 2),
        "data": {
            "_truncated": True,
            "original_bytes": len(encoded),
            "preview": summary_preview,
        },
    }
