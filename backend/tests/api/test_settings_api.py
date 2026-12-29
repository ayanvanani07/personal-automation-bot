"""API tests for /api/v1/settings endpoints."""

import pytest
from fastapi.testclient import TestClient


@pytest.mark.api
def test_settings_put_get_and_list_flow(api_client: TestClient) -> None:
    empty_resp = api_client.get("/api/v1/settings")
    assert empty_resp.status_code == 200
    assert empty_resp.json()["total"] == 0

    put_resp = api_client.put(
        "/api/v1/settings/ui.density",
        json={
            "value": "compact",
            "value_type": "string",
            "description": "UI spacing preference",
        },
    )
    assert put_resp.status_code == 200
    created = put_resp.json()
    assert created["key"] == "ui.density"
    assert created["value"] == "compact"

    # Update via PUT
    update_resp = api_client.put(
        "/api/v1/settings/ui.density",
        json={
            "value": "comfortable",
            "value_type": "string",
        },
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["value"] == "comfortable"

    get_resp = api_client.get("/api/v1/settings/ui.density")
    assert get_resp.status_code == 200
    assert get_resp.json()["value"] == "comfortable"

    list_resp = api_client.get("/api/v1/settings?limit=10&offset=0")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1


@pytest.mark.api
def test_settings_validation_and_missing_key_errors(api_client: TestClient) -> None:
    missing_resp = api_client.get("/api/v1/settings/does.not.exist")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error"] == "not_found"

    invalid_type_resp = api_client.put(
        "/api/v1/settings/retry.limit",
        json={"value": "not-an-integer", "value_type": "integer"},
    )
    assert invalid_type_resp.status_code == 422

    secret_key_resp = api_client.put(
        "/api/v1/settings/openai_api_key",
        json={"value": "sk-plaintext", "value_type": "string"},
    )
    assert secret_key_resp.status_code == 422
    assert secret_key_resp.json()["error"] == "validation_error"
