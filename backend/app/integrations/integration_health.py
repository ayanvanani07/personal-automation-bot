"""Integration connectivity health diagnostic service and DB status updater."""

import time
from typing import Any

from sqlalchemy.orm import Session

from app.core.constants import (
    IntegrationConnectionStatus,
    IntegrationErrorCode,
    IntegrationProvider,
)
from app.events.event_types import EventType
from app.integrations.exceptions import IntegrationError
from app.integrations.integration_events import IntegrationEventPublisher
from app.integrations.integration_registry import IntegrationRegistry
from app.integrations.schemas import IntegrationHealthResponse
from app.integrations.token_manager import TokenManager
from app.models.integration import IntegrationConnection
from app.utils.datetime_utils import utc_now


class IntegrationHealthService:
    """Run non-destructive health probes against connected integration providers."""

    def __init__(
        self,
        *,
        registry: IntegrationRegistry,
        tokens: TokenManager,
        events: IntegrationEventPublisher,
    ) -> None:
        self._registry = registry
        self._tokens = tokens
        self._events = events

    def check_connection_health(
        self,
        db: Session,
        connection: IntegrationConnection,
    ) -> IntegrationHealthResponse:
        provider = IntegrationProvider(connection.provider)
        adapter = self._registry.get(provider)
        checked_at = utc_now()
        started = time.perf_counter()

        try:
            access_token = self._tokens.get_valid_access_token(db, connection)
            result = adapter.check_health(connection, access_token)
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            connection.last_health_check_at = checked_at
            connection.last_error = None if result.healthy else result.message
            if not result.healthy and result.status in {
                IntegrationConnectionStatus.ERROR,
                IntegrationConnectionStatus.EXPIRED,
                IntegrationConnectionStatus.REVOKED,
            }:
                connection.connection_status = result.status.value
            db.commit()
            response = result.model_copy(
                update={
                    "checked_at": checked_at,
                    "latency_ms": result.latency_ms if result.latency_ms is not None else latency_ms,
                }
            )
        except IntegrationError as exc:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            connection.last_health_check_at = checked_at
            connection.last_error = exc.message
            if exc.integration_error_code == IntegrationErrorCode.TOKEN_REVOKED:
                connection.connection_status = IntegrationConnectionStatus.REVOKED.value
            elif exc.integration_error_code == IntegrationErrorCode.TOKEN_EXPIRED:
                connection.connection_status = IntegrationConnectionStatus.EXPIRED.value
            elif exc.integration_error_code != IntegrationErrorCode.OAUTH_NOT_CONFIGURED:
                connection.connection_status = IntegrationConnectionStatus.ERROR.value
            db.commit()
            response = IntegrationHealthResponse(
                provider=provider,
                connection_id=connection.id,
                healthy=False,
                status=IntegrationConnectionStatus(connection.connection_status),
                checked_at=checked_at,
                latency_ms=latency_ms,
                message=exc.message,
            )

        payload: dict[str, Any] = {
            "provider": provider.value,
            "connection_id": str(connection.id),
            "account_identifier": connection.account_identifier,
            "healthy": response.healthy,
            "status": response.status.value,
        }
        self._events.emit(EventType.INTEGRATION_HEALTH_UPDATED, payload)
        return response
