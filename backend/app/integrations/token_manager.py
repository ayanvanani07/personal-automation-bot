"""OAuth access token expiration checks, refresh flow, and revocation state updates."""

import threading
from datetime import UTC, timedelta
from typing import Any
from urllib.parse import urlparse

import httpx2
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.constants import (
    IntegrationConnectionStatus,
    IntegrationErrorCode,
    IntegrationProvider,
)
from app.events.event_types import EventType
from app.integrations.credential_manager import (
    IntegrationCredentialVault,
    StoredTokenBundle,
)
from app.integrations.exceptions import IntegrationError
from app.integrations.integration_config import (
    get_provider_spec,
    resolve_oauth_client_credentials,
)
from app.integrations.integration_events import IntegrationEventPublisher
from app.models.integration import IntegrationConnection
from app.utils.datetime_utils import utc_now

_TOKEN_EXPIRY_SKEW = timedelta(seconds=60)


class TokenManager:
    """Manage token expiration, encrypted rotation, and revocation per integration connection."""

    def __init__(
        self,
        *,
        settings: Settings,
        vault: IntegrationCredentialVault,
        events: IntegrationEventPublisher,
        client_factory: Any,
    ) -> None:
        self._settings = settings
        self._vault = vault
        self._events = events
        self._client_factory = client_factory
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    def _lock_for(self, key: str) -> threading.Lock:
        with self._locks_guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            return lock

    def get_valid_access_token(
        self,
        db: Session,
        connection: IntegrationConnection,
        *,
        force_refresh: bool = False,
    ) -> str:
        """Return a usable decrypted access token, refreshing safely if expired."""
        provider = IntegrationProvider(connection.provider)
        status_val = IntegrationConnectionStatus(connection.connection_status)
        if status_val == IntegrationConnectionStatus.REVOKED:
            raise IntegrationError(
                IntegrationErrorCode.TOKEN_REVOKED,
                f"Connection '{connection.account_identifier}' has been revoked. Please reconnect.",
                provider=provider.value,
            )
        if status_val == IntegrationConnectionStatus.DISCONNECTED or not connection.credential_ref:
            raise IntegrationError(
                IntegrationErrorCode.CONNECTION_NOT_FOUND,
                f"Connection '{connection.account_identifier}' is disconnected.",
                provider=provider.value,
            )

        with self._lock_for(str(connection.id)):
            bundle = self._vault.load_tokens(connection.credential_ref, provider=provider)
            now = utc_now()
            is_expiring = (
                bundle.expires_at is not None
                and bundle.expires_at.astimezone(UTC) <= now + _TOKEN_EXPIRY_SKEW
            )
            if not force_refresh and not is_expiring and status_val == IntegrationConnectionStatus.CONNECTED:
                return bundle.access_token

            if not is_expiring and not force_refresh:
                return bundle.access_token

            if not bundle.refresh_token:
                connection.connection_status = IntegrationConnectionStatus.EXPIRED.value
                connection.last_error = "Access token expired and no refresh token is available."
                db.commit()
                self._events.emit(
                    EventType.INTEGRATION_TOKEN_EXPIRED,
                    {
                        "connection_id": str(connection.id),
                        "provider": provider.value,
                        "account_identifier": connection.account_identifier,
                    },
                )
                raise IntegrationError(
                    IntegrationErrorCode.TOKEN_EXPIRED,
                    "Integration access token expired; reconnect the account to issue a new token.",
                    provider=provider.value,
                )

            return self._refresh_token(db, connection, provider, bundle)

    def _refresh_token(
        self,
        db: Session,
        connection: IntegrationConnection,
        provider: IntegrationProvider,
        bundle: StoredTokenBundle,
    ) -> str:
        spec = get_provider_spec(provider)
        client_id, client_secret, _ = resolve_oauth_client_credentials(self._settings, provider)
        if not client_id or not client_secret:
            raise IntegrationError(
                IntegrationErrorCode.OAUTH_NOT_CONFIGURED,
                f"OAuth credentials are not configured for '{provider.value}' token refresh.",
                provider=provider.value,
            )

        transport_key = f"{spec.oauth_family}_oauth"
        parsed = urlparse(spec.token_url)
        client: httpx2.Client = self._client_factory(
            transport_key,
            base_url=f"{parsed.scheme}://{parsed.netloc}",
        )
        try:
            with client:
                response = client.post(
                    spec.token_url,
                    data={
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "refresh_token": bundle.refresh_token or "",
                        "grant_type": "refresh_token",
                    },
                    headers={"Accept": "application/json"},
                )
        except httpx2.TimeoutException as exc:
            raise IntegrationError(
                IntegrationErrorCode.NETWORK_TIMEOUT,
                f"Timed out refreshing OAuth token for '{provider.value}'.",
                provider=provider.value,
            ) from exc
        except httpx2.HTTPError as exc:
            raise IntegrationError(
                IntegrationErrorCode.PROVIDER_UNAVAILABLE,
                f"Network failure refreshing OAuth token for '{provider.value}'.",
                provider=provider.value,
            ) from exc

        if response.status_code in {400, 401}:
            err_body: dict[str, Any] = {}
            try:
                err_body = response.json()
            except ValueError:
                err_body = {}
            err_code_text = str(err_body.get("error") or "").lower()
            if "invalid_grant" in err_code_text or "revoked" in err_code_text or response.status_code == 401:
                connection.connection_status = IntegrationConnectionStatus.REVOKED.value
                connection.last_error = "OAuth refresh token was revoked by user or provider."
                db.commit()
                self._events.emit(
                    EventType.INTEGRATION_CONNECTION_FAILED,
                    {
                        "connection_id": str(connection.id),
                        "provider": provider.value,
                        "status": connection.connection_status,
                        "reason": connection.last_error,
                    },
                )
                raise IntegrationError(
                    IntegrationErrorCode.TOKEN_REVOKED,
                    connection.last_error,
                    provider=provider.value,
                )

            connection.connection_status = IntegrationConnectionStatus.EXPIRED.value
            connection.last_error = "OAuth token refresh rejected by provider."
            db.commit()
            raise IntegrationError(
                IntegrationErrorCode.TOKEN_EXPIRED,
                connection.last_error,
                provider=provider.value,
            )

        if response.status_code >= 500:
            raise IntegrationError(
                IntegrationErrorCode.PROVIDER_UNAVAILABLE,
                f"OAuth provider unavailable during token refresh (HTTP {response.status_code}).",
                provider=provider.value,
            )

        if response.status_code != 200:
            raise IntegrationError(
                IntegrationErrorCode.OAUTH_EXCHANGE_FAILED,
                f"Failed to refresh OAuth token (HTTP {response.status_code}).",
                provider=provider.value,
            )

        token_data = response.json()
        new_access = str(token_data.get("access_token") or "").strip()
        if not new_access:
            raise IntegrationError(
                IntegrationErrorCode.OAUTH_EXCHANGE_FAILED,
                "OAuth token refresh response omitted access_token.",
                provider=provider.value,
            )

        expires_in = token_data.get("expires_in")
        expires_at = (
            utc_now() + timedelta(seconds=int(expires_in))
            if isinstance(expires_in, (int, float)) and int(expires_in) > 0
            else bundle.expires_at
        )
        new_bundle = StoredTokenBundle(
            access_token=new_access,
            refresh_token=str(token_data.get("refresh_token") or "").strip() or bundle.refresh_token,
            token_type=str(token_data.get("token_type") or bundle.token_type or "Bearer"),
            expires_at=expires_at,
            scopes=list(bundle.scopes),
        )
        assert connection.credential_ref is not None
        self._vault.save_tokens(
            provider=provider,
            connection_id=connection.id,
            bundle=new_bundle,
        )
        connection.connection_status = IntegrationConnectionStatus.CONNECTED.value
        connection.last_error = None
        db.commit()
        self._events.emit(
            EventType.INTEGRATION_TOKEN_REFRESHED,
            {
                "connection_id": str(connection.id),
                "provider": provider.value,
                "account_identifier": connection.account_identifier,
            },
        )
        return new_access

    def mark_token_expired(
        self,
        db: Session,
        connection: IntegrationConnection,
        reason: str,
    ) -> None:
        connection.connection_status = IntegrationConnectionStatus.EXPIRED.value
        connection.last_error = reason
        db.commit()
        self._events.emit(
            EventType.INTEGRATION_TOKEN_EXPIRED,
            {
                "connection_id": str(connection.id),
                "provider": connection.provider,
                "account_identifier": connection.account_identifier,
            },
        )

    def revoke_and_clear_tokens(
        self,
        db: Session,
        connection: IntegrationConnection,
    ) -> bool:
        """Attempt upstream revocation cleanly and always remove encrypted local tokens."""
        provider = IntegrationProvider(connection.provider)
        spec = get_provider_spec(provider)
        revoked_upstream = False

        if connection.credential_ref:
            try:
                bundle = self._vault.load_tokens(connection.credential_ref, provider=provider)
                token_to_revoke = bundle.refresh_token or bundle.access_token
                if spec.revoke_url and token_to_revoke:
                    client: httpx2.Client = self._client_factory(
                        f"{spec.oauth_family}_oauth",
                        base_url="https://oauth2.googleapis.com",
                    )
                    with client:
                        resp = client.post(
                            spec.revoke_url,
                            data={"token": token_to_revoke},
                            headers={"Content-Type": "application/x-www-form-urlencoded"},
                        )
                        revoked_upstream = resp.status_code in {200, 204}
                elif provider == IntegrationProvider.GITHUB and bundle.access_token:
                    client_id, client_secret, _ = resolve_oauth_client_credentials(
                        self._settings, provider
                    )
                    if client_id and client_secret:
                        gh_client: httpx2.Client = self._client_factory(
                            "github",
                            base_url="https://api.github.com",
                        )
                        with gh_client:
                            resp = gh_client.request(
                                "DELETE",
                                f"/applications/{client_id}/token",
                                auth=(client_id, client_secret),
                                json={"access_token": bundle.access_token},
                                headers={"Accept": "application/vnd.github+json"},
                            )
                            revoked_upstream = resp.status_code in {200, 204}
            except IntegrationError:
                pass
            except httpx2.HTTPError:
                pass
            finally:
                self._vault.delete_tokens(connection.credential_ref)

        connection.connection_status = IntegrationConnectionStatus.DISCONNECTED.value
        connection.credential_ref = None
        connection.last_error = None
        db.commit()
        self._events.emit(
            EventType.INTEGRATION_DISCONNECTED,
            {
                "connection_id": str(connection.id),
                "provider": provider.value,
                "account_identifier": connection.account_identifier,
                "revoked_upstream": revoked_upstream,
            },
        )
        return revoked_upstream
