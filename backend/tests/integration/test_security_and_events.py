"""Integration tests for approval lifecycle, permission verification, and WebSocket events."""

import pytest
from fastapi.testclient import TestClient

from app.core.constants import ApprovalStatus, RiskLevel, ToolCategory
from app.core.exceptions import InvalidStateTransitionError, PermissionDeniedError
from app.schemas.approval import ApprovalCreate
from app.schemas.task import TaskCreate
from app.security.approval_manager import ApprovalManager
from app.security.permission_manager import PermissionManager
from app.services import approval_service, task_service


@pytest.mark.integration
def test_approval_lifecycle_and_replay_protection(db_session, isolated_settings) -> None:
    task = task_service.create_task(db_session, TaskCreate(title="Overwrite Report"))
    approval = approval_service.create_approval_request(
        db_session,
        ApprovalCreate(
            task_id=task.id,
            action_type="file_writer",
            target="reports/summary.txt",
            parameters_snapshot={"path": "reports/summary.txt", "content": "v2", "mode": "overwrite"},
        ),
    )
    assert approval.status == ApprovalStatus.PENDING.value

    perm_mgr = PermissionManager()
    allowed_roots = isolated_settings.resolved_allowed_filesystem_roots

    # Cannot execute while pending
    with pytest.raises(PermissionDeniedError):
        perm_mgr.check_tool_execution(
            db=db_session,
            tool_name="file_writer",
            tool_enabled=True,
            category=ToolCategory.FILESYSTEM,
            default_risk=RiskLevel.MEDIUM,
            parameters={"path": "reports/summary.txt", "content": "v2", "mode": "overwrite"},
            target="reports/summary.txt",
            allowed_roots=allowed_roots,
            approval_id=approval.id,
        )

    approved = approval_service.approve_request(db_session, approval.id)
    assert approved.status == ApprovalStatus.APPROVED.value

    # Cannot approve twice
    with pytest.raises(InvalidStateTransitionError):
        ApprovalManager().approve(db_session, approval.id)

    # First authorized execution consumes approval atomically
    first_auth = perm_mgr.authorize_tool_execution(
        db=db_session,
        tool_name="file_writer",
        tool_enabled=True,
        category=ToolCategory.FILESYSTEM,
        default_risk=RiskLevel.MEDIUM,
        parameters={"path": "reports/summary.txt", "content": "v2", "mode": "overwrite"},
        target="reports/summary.txt",
        allowed_roots=allowed_roots,
        approval_id=approval.id,
    )
    assert first_auth.allowed is True
    assert first_auth.verified_approval is not None
    assert first_auth.verified_approval.consumed_at is not None

    # Replay attempt with already consumed approval fails closed
    with pytest.raises(PermissionDeniedError):
        perm_mgr.authorize_tool_execution(
            db=db_session,
            tool_name="file_writer",
            tool_enabled=True,
            category=ToolCategory.FILESYSTEM,
            default_risk=RiskLevel.MEDIUM,
            parameters={"path": "reports/summary.txt", "content": "v2", "mode": "overwrite"},
            target="reports/summary.txt",
            allowed_roots=allowed_roots,
            approval_id=approval.id,
        )

    # Mismatched parameters/target rejected
    with pytest.raises(PermissionDeniedError):
        perm_mgr.check_tool_execution(
            db=db_session,
            tool_name="file_writer",
            tool_enabled=True,
            category=ToolCategory.FILESYSTEM,
            default_risk=RiskLevel.MEDIUM,
            parameters={"path": "reports/other.txt", "content": "v2", "mode": "overwrite"},
            target="reports/other.txt",
            allowed_roots=allowed_roots,
            approval_id=approval.id,
        )


@pytest.mark.integration
def test_websocket_connection_ping_and_event_broadcast(api_client: TestClient) -> None:
    with api_client.websocket_connect("/ws") as websocket:
        welcome = websocket.receive_json()
        assert welcome["event_type"] == "connected"

        websocket.send_text("ping")
        pong = websocket.receive_json()
        assert pong["event_type"] == "pong"

        # Triggering a setting update broadcasts setting.updated over the open WebSocket
        put_resp = api_client.put(
            "/api/v1/settings/ws.test",
            json={"value": "true", "value_type": "boolean"},
        )
        assert put_resp.status_code == 200
        event = websocket.receive_json()
        assert event["event_type"] == "setting.updated"
        assert event["payload"]["key"] == "ws.test"
