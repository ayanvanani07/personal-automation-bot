"""Unit tests for risk classification, policy engine, audit sanitization, and DPAPI vault."""

import os
import sys
from pathlib import Path

import pytest

from app.core.constants import PolicyDecision, RiskLevel, ToolCategory
from app.core.exceptions import DomainValidationError
from app.core.security import sanitize_payload_for_audit
from app.security.credential_manager import (
    CredentialManager,
    InMemoryCredentialStore,
    WindowsDPAPICredentialStore,
)
from app.security.policy_engine import PolicyEngine
from app.security.risk_classifier import RiskClassifier


@pytest.mark.unit
def test_risk_classifier_tiers(tmp_path: Path) -> None:
    classifier = RiskClassifier()
    roots = (tmp_path,)

    low = classifier.classify(
        tool_name="file_reader",
        category=ToolCategory.FILESYSTEM,
        default_risk=RiskLevel.LOW,
        parameters={"path": "notes.txt"},
        allowed_roots=roots,
    )
    assert low.level == RiskLevel.LOW

    medium = classifier.classify(
        tool_name="file_writer",
        category=ToolCategory.FILESYSTEM,
        default_risk=RiskLevel.MEDIUM,
        parameters={"path": "notes.txt", "mode": "create"},
        allowed_roots=roots,
    )
    assert medium.level == RiskLevel.MEDIUM

    high = classifier.classify(
        tool_name="file_writer",
        category=ToolCategory.FILESYSTEM,
        default_risk=RiskLevel.MEDIUM,
        parameters={"path": "notes.txt", "mode": "overwrite"},
        allowed_roots=roots,
    )
    assert high.level == RiskLevel.HIGH

    critical_proc = classifier.classify(
        tool_name="process_manager",
        category=ToolCategory.SYSTEM,
        default_risk=RiskLevel.LOW,
        parameters={"action": "terminate", "pid": 99999},
    )
    assert critical_proc.level == RiskLevel.CRITICAL

    critical_secret = classifier.classify(
        tool_name="file_reader",
        category=ToolCategory.FILESYSTEM,
        default_risk=RiskLevel.LOW,
        parameters={"path": ".env"},
        allowed_roots=roots,
    )
    assert critical_secret.level == RiskLevel.CRITICAL


@pytest.mark.unit
def test_policy_engine_boundaries_and_approvals(tmp_path: Path) -> None:
    classifier = RiskClassifier()
    engine = PolicyEngine(require_approval_for_high_risk=True)
    roots = (tmp_path,)

    # Disabled tool denied
    disabled = engine.evaluate(
        tool_name="system_info",
        tool_enabled=False,
        category=ToolCategory.SYSTEM,
        risk=classifier.classify(
            tool_name="system_info",
            category=ToolCategory.SYSTEM,
            default_risk=RiskLevel.LOW,
            parameters={},
        ),
        parameters={},
        allowed_roots=roots,
    )
    assert disabled.decision == PolicyDecision.DENY

    # Path escape denied
    escaped = engine.evaluate(
        tool_name="file_reader",
        tool_enabled=True,
        category=ToolCategory.FILESYSTEM,
        risk=classifier.classify(
            tool_name="file_reader",
            category=ToolCategory.FILESYSTEM,
            default_risk=RiskLevel.LOW,
            parameters={"path": "../outside.txt"},
            allowed_roots=roots,
        ),
        parameters={"path": "../outside.txt"},
        allowed_roots=roots,
    )
    assert escaped.decision == PolicyDecision.DENY

    # Self-termination denied
    self_kill = engine.evaluate(
        tool_name="process_manager",
        tool_enabled=True,
        category=ToolCategory.SYSTEM,
        risk=classifier.classify(
            tool_name="process_manager",
            category=ToolCategory.SYSTEM,
            default_risk=RiskLevel.LOW,
            parameters={"action": "terminate", "pid": os.getpid()},
        ),
        parameters={"action": "terminate", "pid": os.getpid()},
        allowed_roots=roots,
    )
    assert self_kill.decision == PolicyDecision.DENY

    # High-risk workspace write requires approval
    overwrite = engine.evaluate(
        tool_name="file_writer",
        tool_enabled=True,
        category=ToolCategory.FILESYSTEM,
        risk=classifier.classify(
            tool_name="file_writer",
            category=ToolCategory.FILESYSTEM,
            default_risk=RiskLevel.MEDIUM,
            parameters={"path": "out.txt", "mode": "overwrite"},
            allowed_roots=roots,
        ),
        parameters={"path": "out.txt", "mode": "overwrite"},
        allowed_roots=roots,
    )
    assert overwrite.decision == PolicyDecision.REQUIRE_APPROVAL


@pytest.mark.unit
def test_credential_manager_memory_and_dpapi(tmp_path: Path) -> None:
    mem_mgr = CredentialManager(InMemoryCredentialStore())
    mem_mgr.set_secret("github.pat", "ghp_super_secret")
    assert mem_mgr.get_secret("github.pat") == "ghp_super_secret"
    masked = mem_mgr.list_masked()
    assert masked == [{"key": "github.pat", "masked_preview": "••••••••"}]

    with pytest.raises(DomainValidationError):
        mem_mgr.set_secret("bad key!", "value")

    assert mem_mgr.delete_secret("github.pat") is True
    assert mem_mgr.delete_secret("github.pat") is False

    if sys.platform == "win32":
        vault_file = tmp_path / "credentials.vault"
        dpapi_mgr = CredentialManager(WindowsDPAPICredentialStore(vault_file))
        dpapi_mgr.set_secret("openai.key", "sk-dpapi-test-123")
        raw_bytes = vault_file.read_bytes()
        assert b"sk-dpapi-test-123" not in raw_bytes
        assert dpapi_mgr.get_secret("openai.key") == "sk-dpapi-test-123"


@pytest.mark.unit
def test_sanitize_payload_for_audit_masks_secrets() -> None:
    payload = {
        "path": "notes.txt",
        "api_key": "secret-key",
        "nested": [{"token": "abc"}, {"safe": 123}],
    }
    sanitized = sanitize_payload_for_audit(payload)
    assert sanitized["path"] == "notes.txt"
    assert sanitized["api_key"] == "[REDACTED]"
    assert sanitized["nested"][0]["token"] == "[REDACTED]"
    assert sanitized["nested"][1]["safe"] == 123
