"""Centralized IntegrationManager handling transports, ownership, tokens, and safe HTTP retries."""

import hashlib
import threading
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

import httpx2
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings
from app.core.constants import (
    IntegrationConnectionStatus,
    IntegrationErrorCode,
    IntegrationProvider,
    IntegrationSyncStatus,
)
from app.database.session import get_session_factory
from app.events.event_manager import EventManager
from app.integrations.credential_manager import IntegrationCredentialVault
from app.integrations.exceptions import IntegrationError
from app.integrations.integration_events import IntegrationEventPublisher
from app.integrations.integration_health import IntegrationHealthService
from app.integrations.integration_registry import IntegrationRegistry
from app.integrations.oauth_manager import OAuthManager
from app.integrations.token_manager import TokenManager
from app.models.integration import (
    IntegrationConnection,
    IntegrationIdempotencyKey,
    IntegrationSyncState,
)
from app.security.credential_manager import CredentialManager
from app.utils.datetime_utils import utc_now

_RECENT_WRITE_TTL = timedelta(minutes=15)


class IntegrationManager:
    """Own OAuth flows, vault tokens, connection ownership, health checks, and external HTTP calls."""

    def __init__(
        self,
        *,
        settings: Settings,
        credential_manager: CredentialManager,
        registry: IntegrationRegistry | None = None,
        event_manager: EventManager | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._events = IntegrationEventPublisher(event_manager)
        self._vault = IntegrationCredentialVault(credential_manager)
        self._registry = registry or IntegrationRegistry()
        self._sleep = sleep_fn
        self._transports: dict[str, httpx2.BaseTransport] = {}
        self._idempotency_lock = threading.Lock()

        self._tokens = TokenManager(
            settings=settings,
            vault=self._vault,
            events=self._events,
            client_factory=self.create_http_client,
        )
        self._oauth = OAuthManager(
            settings=settings,
            vault=self._vault,
            events=self._events,
            client_factory=self.create_http_client,
        )
        self._health = IntegrationHealthService(
            registry=self._registry,
            tokens=self._tokens,
            events=self._events,
        )

    @property
    def registry(self) -> IntegrationRegistry:
        return self._registry

    @property
    def oauth(self) -> OAuthManager:
        return self._oauth

    @property
    def tokens(self) -> TokenManager:
        return self._tokens

    @property
    def health(self) -> IntegrationHealthService:
        return self._health

    @property
    def events(self) -> IntegrationEventPublisher:
        return self._events

    @property
    def settings(self) -> Settings:
        return self._settings

    def set_transport_override(
        self,
        transport_key: str,
        transport: httpx2.BaseTransport | None,
    ) -> None:
        """Install or clear an httpx2 BaseTransport override for deterministic testing."""
        if transport is None:
            self._transports.pop(transport_key, None)
        else:
            self._transports[transport_key] = transport

    def create_http_client(
        self,
        transport_key: str,
        *,
        base_url: str | None = None,
    ) -> httpx2.Client:
        transport = self._transports.get(transport_key) or self._transports.get("default")
        kwargs: dict[str, Any] = {
            "timeout": self._settings.integration_request_timeout_seconds,
            "follow_redirects": False,
        }
        if base_url is not None:
            kwargs["base_url"] = base_url
        if transport is not None:
            kwargs["transport"] = transport
        return httpx2.Client(**kwargs)

    def resolve_connection(
        self,
        db: Session,
        *,
        provider: IntegrationProvider,
        connection_id: UUID | str | None = None,
        required_scopes: tuple[str, ...] = (),
        any_of_scopes: tuple[str, ...] = (),
    ) -> tuple[IntegrationConnection, str]:
        """Verify ownership, status, and scopes before returning a valid decrypted token."""
        if connection_id is not None:
            conn_uuid = (
                connection_id
                if isinstance(connection_id, UUID)
                else UUID(str(connection_id).strip())
            )
            connection = db.scalar(
                select(IntegrationConnection)
                .options(selectinload(IntegrationConnection.sync_states))
                .where(IntegrationConnection.id == conn_uuid)
            )
            if connection is None:
                raise IntegrationError(
                    IntegrationErrorCode.CONNECTION_NOT_FOUND,
                    f"Integration connection '{conn_uuid}' was not found.",
                    provider=provider.value,
                )
            if connection.provider != provider.value:
                raise IntegrationError(
                    IntegrationErrorCode.ACCOUNT_OWNERSHIP_MISMATCH,
                    f"Connection '{conn_uuid}' belongs to '{connection.provider}', not '{provider.value}'.",
                    provider=provider.value,
                )
        else:
            connection = db.scalar(
                select(IntegrationConnection)
                .options(selectinload(IntegrationConnection.sync_states))
                .where(
                    IntegrationConnection.provider == provider.value,
                    IntegrationConnection.connection_status == IntegrationConnectionStatus.CONNECTED.value,
                )
                .order_by(IntegrationConnection.connected_at.desc(), IntegrationConnection.created_at.desc())
                .limit(1)
            )
            if connection is None:
                raise IntegrationError(
                    IntegrationErrorCode.CONNECTION_NOT_FOUND,
                    f"No active '{provider.value}' account is connected.",
                    provider=provider.value,
                )

        if required_scopes:
            granted = set(connection.granted_scopes or [])
            if not all(scope in granted for scope in required_scopes):
                missing = [s for s in required_scopes if s not in granted]
                raise IntegrationError(
                    IntegrationErrorCode.INSUFFICIENT_SCOPES,
                    f"Connected '{provider.value}' account lacks required scope(s): {', '.join(missing)}.",
                    provider=provider.value,
                )

        if any_of_scopes:
            granted = set(connection.granted_scopes or [])
            if not any(scope in granted for scope in any_of_scopes):
                raise IntegrationError(
                    IntegrationErrorCode.INSUFFICIENT_SCOPES,
                    f"Connected '{provider.value}' account lacks one of the required scopes: {', '.join(any_of_scopes)}.",
                    provider=provider.value,
                )

        access_token = self._tokens.get_valid_access_token(db, connection)
        return connection, access_token

    def reserve_idempotency_key(
        self,
        *,
        provider: IntegrationProvider,
        connection_id: UUID,
        operation: str,
        idempotency_key: str | None,
        db: Session | None = None,
    ) -> str | None:
        """Prevent duplicate external writes across restarts using persistent SQLite idempotency keys."""
        if not idempotency_key or not idempotency_key.strip():
            return None
        compound = f"{provider.value}:{connection_id}:{operation}:{idempotency_key.strip()}"
        key_hash = hashlib.sha256(compound.encode("utf-8")).hexdigest()
        now = utc_now()
        with self._idempotency_lock:
            own_session: Session | None = None
            target_db = db
            if target_db is None:
                own_session = get_session_factory()()
                target_db = own_session
            try:
                target_db.execute(
                    delete(IntegrationIdempotencyKey).where(
                        IntegrationIdempotencyKey.expires_at <= now
                    )
                )
                target_db.add(
                    IntegrationIdempotencyKey(
                        key_hash=key_hash,
                        provider=provider.value,
                        connection_id=connection_id,
                        operation=operation[:120],
                        expires_at=now + _RECENT_WRITE_TTL,
                    )
                )
                try:
                    target_db.commit()
                except IntegrityError as exc:
                    target_db.rollback()
                    raise IntegrationError(
                        IntegrationErrorCode.DUPLICATE_OPERATION_PREVENTED,
                        f"Duplicate external write prevented for idempotency_key '{idempotency_key}'.",
                        provider=provider.value,
                    ) from exc
            finally:
                if own_session is not None:
                    own_session.close()
        return compound

    def record_sync_state(
        self,
        db: Session,
        connection: IntegrationConnection,
        *,
        resource_type: str,
        status: IntegrationSyncStatus,
        cursor: str | None = None,
        error: str | None = None,
    ) -> None:
        now = utc_now()
        state_row = db.scalar(
            select(IntegrationSyncState).where(
                IntegrationSyncState.connection_id == connection.id,
                IntegrationSyncState.resource_type == resource_type,
            )
        )
        if state_row is None:
            state_row = IntegrationSyncState(
                connection_id=connection.id,
                resource_type=resource_type,
                sync_status=status.value,
            )
            db.add(state_row)
        state_row.sync_status = status.value
        if cursor is not None:
            state_row.sync_cursor = cursor
        state_row.error_information = error
        if status == IntegrationSyncStatus.COMPLETED:
            state_row.last_synced_at = now
            connection.last_synced_at = now
        db.commit()

    def request_api(
        self,
        db: Session,
        *,
        provider: IntegrationProvider,
        connection: IntegrationConnection,
        access_token: str,
        transport_key: str,
        base_url: str,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
        idempotent: bool = False,
    ) -> httpx2.Response:
        """Execute HTTP request with 401 token refresh, rate-limit mapping, and idempotent-only retries."""
        upper_method = method.upper()
        allow_retry = idempotent and upper_method in {"GET", "HEAD"}
        max_attempts = 1 + (max(0, self._settings.integration_max_retries) if allow_retry else 0)
        current_token = access_token
        refreshed_once = False

        for attempt in range(1, max_attempts + 1):
            headers = {
                "Authorization": f"Bearer {current_token}",
                "Accept": "application/json",
            }
            if extra_headers:
                headers.update(extra_headers)

            client = self.create_http_client(transport_key, base_url=base_url)
            try:
                with client:
                    response = client.request(
                        upper_method,
                        path,
                        params=params,
                        json=json_body,
                        headers=headers,
                    )
            except httpx2.TimeoutException as exc:
                if allow_retry and attempt < max_attempts:
                    self._sleep(0.05)
                    continue
                raise IntegrationError(
                    IntegrationErrorCode.NETWORK_TIMEOUT,
                    f"External request to '{provider.value}' timed out.",
                    provider=provider.value,
                ) from exc
            except httpx2.HTTPError as exc:
                if allow_retry and attempt < max_attempts:
                    self._sleep(0.05)
                    continue
                raise IntegrationError(
                    IntegrationErrorCode.PROVIDER_UNAVAILABLE,
                    f"Network error communicating with '{provider.value}'.",
                    provider=provider.value,
                ) from exc

            if response.status_code == 401:
                if not refreshed_once:
                    refreshed_once = True
                    current_token = self._tokens.get_valid_access_token(
                        db,
                        connection,
                        force_refresh=True,
                    )
                    client2 = self.create_http_client(transport_key, base_url=base_url)
                    retry_headers = {**headers, "Authorization": f"Bearer {current_token}"}
                    with client2:
                        response = client2.request(
                            upper_method,
                            path,
                            params=params,
                            json=json_body,
                            headers=retry_headers,
                        )
                if response.status_code == 401:
                    self._tokens.mark_token_expired(
                        db, connection, "External provider rejected token with HTTP 401."
                    )
                    raise IntegrationError(
                        IntegrationErrorCode.TOKEN_EXPIRED,
                        "Access token expired or invalid; please reconnect integration.",
                        provider=provider.value,
                    )

            retry_after_raw = response.headers.get("Retry-After")
            retry_after = int(retry_after_raw) if retry_after_raw and retry_after_raw.isdigit() else None

            if response.status_code == 429 or (
                response.status_code == 403 and response.headers.get("X-RateLimit-Remaining") == "0"
            ):
                if allow_retry and attempt < max_attempts:
                    self._sleep(min(float(retry_after or 1), 1.0))
                    continue
                raise IntegrationError(
                    IntegrationErrorCode.RATE_LIMIT_EXCEEDED,
                    f"Rate limit exceeded for '{provider.value}'.",
                    provider=provider.value,
                    retry_after_seconds=retry_after,
                )

            if response.status_code in {502, 503, 504}:
                if allow_retry and attempt < max_attempts:
                    self._sleep(min(float(retry_after or 1), 1.0))
                    continue
                raise IntegrationError(
                    IntegrationErrorCode.PROVIDER_UNAVAILABLE,
                    f"Provider '{provider.value}' temporarily unavailable (HTTP {response.status_code}).",
                    provider=provider.value,
                )

            if response.status_code == 404:
                raise IntegrationError(
                    IntegrationErrorCode.RESOURCE_NOT_FOUND,
                    f"Requested '{provider.value}' resource was not found.",
                    provider=provider.value,
                )
            if response.status_code == 403:
                raise IntegrationError(
                    IntegrationErrorCode.PERMISSION_DENIED,
                    f"Permission denied by '{provider.value}' API (HTTP 403).",
                    provider=provider.value,
                )
            if response.status_code in {400, 422}:
                raise IntegrationError(
                    IntegrationErrorCode.INVALID_REQUEST,
                    f"External '{provider.value}' API rejected request (HTTP {response.status_code}).",
                    provider=provider.value,
                )
            if response.status_code >= 400:
                raise IntegrationError(
                    IntegrationErrorCode.PROVIDER_UNAVAILABLE,
                    f"External '{provider.value}' API returned error HTTP {response.status_code}.",
                    provider=provider.value,
                )
            return response

        raise IntegrationError(
            IntegrationErrorCode.PROVIDER_UNAVAILABLE,
            f"External '{provider.value}' request failed after bounded retries.",
            provider=provider.value,
        )
