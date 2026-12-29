"""API tests for /api/v1/conversations and /api/v1/tasks endpoints."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.constants import MessageRole
from app.database.session import get_session_factory
from app.schemas.conversation import MessageCreate
from app.services import conversation_service


@pytest.mark.api
def test_conversations_crud_and_messages_endpoints(api_client: TestClient) -> None:
    create_resp = api_client.post(
        "/api/v1/conversations",
        json={"title": "Phase 2 Test Thread"},
    )
    assert create_resp.status_code == 201
    conv_id = create_resp.json()["id"]

    # Persist chronological messages via service layer
    with get_session_factory()() as db:
        conversation_service.add_message(
            db,
            UUID(conv_id),
            MessageCreate(role=MessageRole.USER, content="Check status"),
        )
        conversation_service.add_message(
            db,
            UUID(conv_id),
            MessageCreate(
                role=MessageRole.ASSISTANT,
                content="Status healthy",
                metadata={"latency_ms": 12},
            ),
        )

    list_resp = api_client.get("/api/v1/conversations?limit=10&offset=0")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1

    get_resp = api_client.get(f"/api/v1/conversations/{conv_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["title"] == "Phase 2 Test Thread"

    patch_resp = api_client.patch(
        f"/api/v1/conversations/{conv_id}",
        json={"title": "Renamed Thread", "status": "archived"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["status"] == "archived"

    msgs_resp = api_client.get(f"/api/v1/conversations/{conv_id}/messages?limit=10&offset=0")
    assert msgs_resp.status_code == 200
    msgs_data = msgs_resp.json()
    assert msgs_data["total"] == 2
    assert [m["content"] for m in msgs_data["items"]] == ["Check status", "Status healthy"]
    assert msgs_data["items"][1]["metadata"] == {"latency_ms": 12}


@pytest.mark.api
def test_tasks_create_list_detail_and_error_cases(api_client: TestClient) -> None:
    conv_id = api_client.post(
        "/api/v1/conversations",
        json={"title": "Task Host"},
    ).json()["id"]

    create_resp = api_client.post(
        "/api/v1/tasks",
        json={
            "title": "Backup Database",
            "description": "Snapshot SQLite database",
            "conversation_id": conv_id,
            "priority": 3,
            "steps": [
                {"sequence": 2, "name": "Verify checksum"},
                {"sequence": 1, "name": "Copy database file"},
            ],
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    task_id = created["id"]
    assert created["status"] == "pending"
    assert [step["sequence"] for step in created["steps"]] == [1, 2]

    list_resp = api_client.get("/api/v1/tasks?status=pending&limit=10&offset=0")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1

    filtered_empty = api_client.get("/api/v1/tasks?status=completed")
    assert filtered_empty.status_code == 200
    assert filtered_empty.json()["total"] == 0

    detail_resp = api_client.get(f"/api/v1/tasks/{task_id}")
    assert detail_resp.status_code == 200
    assert len(detail_resp.json()["steps"]) == 2

    # Error cases: 404 & 422
    assert api_client.get(f"/api/v1/tasks/{uuid4()}").status_code == 404
    assert api_client.get("/api/v1/tasks/not-a-uuid").status_code == 422
    assert api_client.get(f"/api/v1/conversations/{uuid4()}").status_code == 404
    assert api_client.get(f"/api/v1/conversations/{uuid4()}/messages").status_code == 404
    assert api_client.post("/api/v1/conversations", json={"title": "   "}).status_code == 422


@pytest.mark.api
def test_database_error_handler_hides_internal_details(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise_db_error(*_args, **_kwargs):
        raise OperationalError("SELECT * FROM secret_internal", {}, Exception("raw sqlite leak"))

    monkeypatch.setattr("app.services.task_service.list_tasks", _raise_db_error)
    response = api_client.get("/api/v1/tasks")

    assert response.status_code == 500
    payload = response.json()
    assert payload["error"] == "database_error"
    assert "raw sqlite leak" not in response.text
    assert "secret_internal" not in response.text
