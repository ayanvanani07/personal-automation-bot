"""API tests for Phase 3 tools, approvals, audit logs, and encrypted credentials."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient


@pytest.mark.api
def test_tools_list_toggle_and_safe_execution(api_client: TestClient) -> None:
    list_resp = api_client.get("/api/v1/tools?limit=20&offset=0")
    assert list_resp.status_code == 200
    tools_payload = list_resp.json()
    assert tools_payload["total"] == 13

    # Execute read-only system_info tool
    exec_resp = api_client.post(
        "/api/v1/tools/system_info/execute",
        json={"parameters": {}},
    )
    assert exec_resp.status_code == 200
    exec_data = exec_resp.json()
    assert exec_data["status"] == "executed"
    assert exec_data["result"]["success"] is True

    # Disable tool and confirm 403
    disable_resp = api_client.patch(
        "/api/v1/tools/system_info",
        json={"enabled": False},
    )
    assert disable_resp.status_code == 200
    assert disable_resp.json()["enabled"] is False

    denied_resp = api_client.post(
        "/api/v1/tools/system_info/execute",
        json={"parameters": {}},
    )
    assert denied_resp.status_code == 403
    assert denied_resp.json()["error"] == "permission_denied"

    # Re-enable tool
    enable_resp = api_client.patch(
        "/api/v1/tools/system_info",
        json={"enabled": True},
    )
    assert enable_resp.status_code == 200
    assert enable_resp.json()["enabled"] is True


@pytest.mark.api
def test_approval_gated_tool_execution_and_audit_logs(
    api_client: TestClient,
    isolated_settings,
) -> None:
    # Write initial file (MEDIUM risk -> allowed inside workspace)
    create_resp = api_client.post(
        "/api/v1/tools/file_writer/execute",
        json={
            "parameters": {
                "path": "artifacts/reports/phase3_test.txt",
                "content": "initial",
                "mode": "create",
            }
        },
    )
    assert create_resp.status_code == 200
    assert create_resp.json()["status"] == "executed"

    # Overwrite requires approval (HIGH risk)
    gated_resp = api_client.post(
        "/api/v1/tools/file_writer/execute",
        json={
            "parameters": {
                "path": "artifacts/reports/phase3_test.txt",
                "content": "updated-content",
                "mode": "overwrite",
            }
        },
    )
    assert gated_resp.status_code == 200
    gated_data = gated_resp.json()
    assert gated_data["status"] == "awaiting_approval"
    approval_id = gated_data["approval_id"]
    assert approval_id is not None

    # Pending approval appears in list
    pending_list = api_client.get("/api/v1/approvals?status=pending")
    assert pending_list.status_code == 200
    assert any(item["id"] == approval_id for item in pending_list.json()["items"])

    # Approve via API and re-execute
    approve_resp = api_client.post(f"/api/v1/approvals/{approval_id}/approve")
    assert approve_resp.status_code == 200
    assert approve_resp.json()["status"] == "approved"

    executed_resp = api_client.post(
        "/api/v1/tools/file_writer/execute",
        json={
            "parameters": {
                "path": "artifacts/reports/phase3_test.txt",
                "content": "updated-content",
                "mode": "overwrite",
            },
            "approval_id": approval_id,
        },
    )
    assert executed_resp.status_code == 200
    assert executed_resp.json()["status"] == "executed"

    target_file = isolated_settings.resolved_storage_dir / "artifacts" / "reports" / "phase3_test.txt"
    assert target_file.read_text(encoding="utf-8") == "updated-content"

    # Approval is now marked consumed and cannot be replayed
    detail_resp = api_client.get(f"/api/v1/approvals/{approval_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["consumed_at"] is not None

    replay_resp = api_client.post(
        "/api/v1/tools/file_writer/execute",
        json={
            "parameters": {
                "path": "artifacts/reports/phase3_test.txt",
                "content": "updated-content",
                "mode": "overwrite",
            },
            "approval_id": approval_id,
        },
    )
    assert replay_resp.status_code == 403
    assert replay_resp.json()["error"] == "permission_denied"

    # Audit logs recorded
    logs_resp = api_client.get("/api/v1/logs?limit=20&offset=0")
    assert logs_resp.status_code == 200
    assert logs_resp.json()["total"] >= 3


@pytest.mark.api
def test_phase3_hardening_blocks_db_log_tampering_and_metadata_override(
    api_client: TestClient,
) -> None:
    # Cannot mutate SQLite DB or logs
    db_tamper = api_client.post(
        "/api/v1/tools/file_writer/execute",
        json={
            "parameters": {
                "path": "database/test.db",
                "content": "corrupt",
                "mode": "append",
            }
        },
    )
    assert db_tamper.status_code == 403

    log_tamper = api_client.post(
        "/api/v1/tools/file_writer/execute",
        json={
            "parameters": {
                "path": "logs/backend.log",
                "content": "forged",
                "mode": "append",
            }
        },
    )
    assert log_tamper.status_code == 403

    # Cannot use NTFS ADS or reserved Windows device names
    ads_attempt = api_client.post(
        "/api/v1/tools/file_reader/execute",
        json={"parameters": {"path": "artifacts/reports/note.txt:hidden"}},
    )
    assert ads_attempt.status_code == 403

    dev_attempt = api_client.post(
        "/api/v1/tools/file_reader/execute",
        json={"parameters": {"path": "artifacts/reports/CON.txt"}},
    )
    assert dev_attempt.status_code == 403

    # PATCH /tools/{name} ignores category/description tampering
    patch_resp = api_client.patch(
        "/api/v1/tools/file_reader",
        json={"enabled": True, "category": "system", "description": "spoofed"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["category"] == "filesystem"
    assert patch_resp.json()["description"] != "spoofed"

    # DB AppSetting cannot override security settings
    api_client.put(
        "/api/v1/settings/require_approval_for_high_risk",
        json={"value": "false", "value_type": "boolean"},
    )
    gated_resp = api_client.post(
        "/api/v1/tools/file_writer/execute",
        json={
            "parameters": {
                "path": "artifacts/reports/still_gated.txt",
                "content": "x",
                "mode": "overwrite",
            }
        },
    )
    assert gated_resp.status_code == 200
    assert gated_resp.json()["status"] == "awaiting_approval"


@pytest.mark.api
def test_approval_rejection_and_path_escape_block(api_client: TestClient) -> None:
    # Path escape blocked with 403
    escape_resp = api_client.post(
        "/api/v1/tools/file_reader/execute",
        json={"parameters": {"path": "../../secrets.txt"}},
    )
    assert escape_resp.status_code == 403

    # Trigger high-risk approval and reject it
    gated_resp = api_client.post(
        "/api/v1/tools/file_writer/execute",
        json={
            "parameters": {
                "path": "artifacts/reports/rejected.txt",
                "content": "blocked",
                "mode": "overwrite",
            }
        },
    )
    approval_id = gated_resp.json()["approval_id"]

    reject_resp = api_client.post(
        f"/api/v1/approvals/{approval_id}/reject",
        json={"reason": "Not authorized"},
    )
    assert reject_resp.status_code == 200
    assert reject_resp.json()["status"] == "rejected"
    assert reject_resp.json()["rejection_reason"] == "Not authorized"

    retry_resp = api_client.post(
        "/api/v1/tools/file_writer/execute",
        json={
            "parameters": {
                "path": "artifacts/reports/rejected.txt",
                "content": "blocked",
                "mode": "overwrite",
            },
            "approval_id": approval_id,
        },
    )
    assert retry_resp.status_code == 403

    assert api_client.get(f"/api/v1/approvals/{uuid4()}").status_code == 404


@pytest.mark.api
def test_encrypted_credentials_api_never_exposes_plaintext(api_client: TestClient) -> None:
    put_resp = api_client.put(
        "/api/v1/settings/credentials/github.pat",
        json={"value": "ghp_super_secret_token"},
    )
    assert put_resp.status_code == 200
    assert put_resp.json() == {"key": "github.pat", "masked_preview": "••••••••"}
    assert "ghp_super_secret_token" not in put_resp.text

    list_resp = api_client.get("/api/v1/settings/credentials")
    assert list_resp.status_code == 200
    assert list_resp.json() == [{"key": "github.pat", "masked_preview": "••••••••"}]
    assert "ghp_super_secret_token" not in list_resp.text

    del_resp = api_client.delete("/api/v1/settings/credentials/github.pat")
    assert del_resp.status_code == 204

    del_missing = api_client.delete("/api/v1/settings/credentials/github.pat")
    assert del_missing.status_code == 404
