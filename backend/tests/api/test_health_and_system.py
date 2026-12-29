"""API tests for Phase 1 & 2 health, system status, and correlation headers."""

import pytest
from fastapi.testclient import TestClient


@pytest.mark.api
def test_root_endpoint_returns_service_metadata(api_client: TestClient) -> None:
    response = api_client.get("/")

    assert response.status_code == 200
    assert "X-Request-ID" in response.headers
    payload = response.json()
    assert payload["service"] == "Personal Automation Bot"
    assert payload["health"] == "/api/v1/health"


@pytest.mark.api
def test_health_endpoint_reports_connected_sqlite(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/health", headers={"X-Request-ID": "req-health-check"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "req-health-check"
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["database"] == "connected"
    assert payload["environment"] == "test"


@pytest.mark.api
def test_health_endpoint_returns_503_when_database_disconnected(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.api.routes.health.is_database_connected", lambda: False)
    response = api_client.get("/api/v1/health")

    assert response.status_code == 503
    payload = response.json()
    assert payload["status"] == "degraded"
    assert payload["database"] == "disconnected"


@pytest.mark.api
def test_system_status_endpoint_returns_runtime_diagnostics(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/system/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["database_dialect"] == "sqlite"
    assert payload["database_connected"] is True
    assert payload["api_prefix"] == "/api/v1"
    assert payload["uptime_seconds"] >= 0
