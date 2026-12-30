"""Secure OAuth 2.0 flow manager with CSRF state, PKCE, origin checks, and replay protection."""

import base64
import hashlib
import secrets
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx2
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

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
    GITHUB_API_BASE_URL,
    GOOGLE_USERINFO_ENDPOINT,
    get_provider_spec,
    resolve_oauth_client_credentials,
    validate_callback_redirect_uri,
    validate_scopes_least_privilege,
)
from app.integrations.integration_events import IntegrationEventPublisher
from app.integrations.schemas import OAuthStartResponse
from app.models.integration import IntegrationConnection, IntegrationSyncState
from app.utils.datetime_utils import utc_now

_STATE_TTL = timedelta(minutes=10)
_MAX_USED_STATE_CACHE = 1024


@dataclass(slots=True)
class _PendingOAuthState:
    provider: IntegrationProvider
    redirect_uri: str
    origin: str
    scopes: list[str]
    code_verifier: str
    expires_at: datetime


class OAuthManager:
    """Coordinate Google & GitHub OAuth 2.0 authorization URL creation and callback exchanges."""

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
        self._lock = threading.Lock()
        self._pending: dict[str, _PendingOAuthState] = {}
        self._used_states: list[str] = []

    @staticmethod
    def _origin_of(url_or_origin: str) -> str:
        parsed = urlparse(url_or_origin.strip())
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
        return url_or_origin.strip().lower().rstrip("/")

    def _prune_expired_states(self, now: datetime) -> None:
        expired = [k for k, v in self._pending.items() if v.expires_at <= now]
        for key in expired:
            del self._pending[key]

    def start_oauth(
        self,
        provider: IntegrationProvider,
        *,
        requested_scopes: list[str] | None = None,
        redirect_uri_override: str | None = None,
        origin: str | None = None,
    ) -> OAuthStartResponse:
        """Build OAuth authorization URL with single-use state and PKCE challenge."""
        spec = get_provider_spec(provider)
        client_id, client_secret, default_redirect_uri = resolve_oauth_client_credentials(
            self._settings, provider
        )
        if not client_id or not client_secret:
            raise IntegrationError(
                IntegrationErrorCode.OAUTH_NOT_CONFIGURED,
                f"OAuth credentials for '{provider.value}' are not configured in backend environment variables.",
                provider=provider.value,
            )

        effective_redirect = validate_callback_redirect_uri(
            redirect_uri_override or default_redirect_uri,
            settings=self._settings,
            provider=provider,
        )
        scopes = validate_scopes_least_privilege(provider, requested_scopes)
        expected_origin = self._origin_of(origin or effective_redirect)

        state = secrets.token_urlsafe(32)
        code_verifier = secrets.token_urlsafe(48)
        code_challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode("ascii")).digest())
            .decode("ascii")
            .rstrip("=")
        )
        now = utc_now()
        expires_at = now + _STATE_TTL

        with self._lock:
            self._prune_expired_states(now)
            self._pending[state] = _PendingOAuthState(
                provider=provider,
                redirect_uri=effective_redirect,
                origin=expected_origin,
                scopes=scopes,
                code_verifier=code_verifier,
                expires_at=expires_at,
            )

        if spec.oauth_family == "google":
            params = {
                "client_id": client_id,
                "redirect_uri": effective_redirect,
                "response_type": "code",
                "scope": " ".join(scopes),
                "state": state,
                "access_type": "offline",
                "prompt": "consent",
                "include_granted_scopes": "false",
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }
        else:
            params = {
                "client_id": client_id,
                "redirect_uri": effective_redirect,
                "scope": " ".join(scopes),
                "state": state,
                "allow_signup": "false",
            }

        auth_url = f"{spec.auth_url}?{urlencode(params)}"
        return OAuthStartResponse(
            provider=provider,
            authorization_url=auth_url,
            state=state,
            scopes=scopes,
            redirect_uri=effective_redirect,
            expires_at=expires_at,
        )

    def complete_callback(
        self,
        db: Session,
        *,
        provider: IntegrationProvider,
        code: str,
        state: str,
        origin: str | None = None,
    ) -> IntegrationConnection:
        """Validate CSRF state atomically, exchange code for tokens, and persist connection metadata."""
        now = utc_now()
        with self._lock:
            self._prune_expired_states(now)
            if state in self._used_states:
                raise IntegrationError(
                    IntegrationErrorCode.OAUTH_STATE_REPLAYED,
                    "OAuth state token has already been consumed.",
                    provider=provider.value,
                )
            pending = self._pending.pop(state, None)
            if pending is None:
                raise IntegrationError(
                    IntegrationErrorCode.INVALID_OAUTH_STATE,
                    "Invalid or expired OAuth state token.",
                    provider=provider.value,
                )
            self._used_states.append(state)
            if len(self._used_states) > _MAX_USED_STATE_CACHE:
                del self._used_states[: len(self._used_states) - _MAX_USED_STATE_CACHE]

        if pending.provider != provider:
            raise IntegrationError(
                IntegrationErrorCode.INVALID_OAUTH_STATE,
                f"OAuth state belongs to '{pending.provider.value}', not '{provider.value}'.",
                provider=provider.value,
            )

        if origin:
            normalized_origin = self._origin_of(origin)
            if normalized_origin != pending.origin:
                raise IntegrationError(
                    IntegrationErrorCode.OAUTH_ORIGIN_MISMATCH,
                    "OAuth callback origin mismatch rejected.",
                    provider=provider.value,
                )

        spec = get_provider_spec(provider)
        client_id, client_secret, _ = resolve_oauth_client_credentials(self._settings, provider)
        if not client_id or not client_secret:
            raise IntegrationError(
                IntegrationErrorCode.OAUTH_NOT_CONFIGURED,
                f"OAuth credentials for '{provider.value}' are not configured.",
                provider=provider.value,
            )

        token_payload: dict[str, str] = {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code.strip(),
            "redirect_uri": pending.redirect_uri,
        }
        if spec.oauth_family == "google":
            token_payload["grant_type"] = "authorization_code"
            token_payload["code_verifier"] = pending.code_verifier

        parsed_token = urlparse(spec.token_url)
        oauth_client: httpx2.Client = self._client_factory(
            f"{spec.oauth_family}_oauth",
            base_url=f"{parsed_token.scheme}://{parsed_token.netloc}",
        )
        try:
            with oauth_client:
                tok_resp = oauth_client.post(
                    spec.token_url,
                    data=token_payload,
                    headers={"Accept": "application/json"},
                )
        except httpx2.TimeoutException as exc:
            self._emit_connection_failed(provider, "OAuth token exchange timed out.")
            raise IntegrationError(
                IntegrationErrorCode.NETWORK_TIMEOUT,
                f"Timed out exchanging OAuth authorization code for '{provider.value}'.",
                provider=provider.value,
            ) from exc
        except httpx2.HTTPError as exc:
            self._emit_connection_failed(provider, "OAuth token exchange failed due to network error.")
            raise IntegrationError(
                IntegrationErrorCode.PROVIDER_UNAVAILABLE,
                f"Network error contacting OAuth server for '{provider.value}'.",
                provider=provider.value,
            ) from exc

        if tok_resp.status_code != 200:
            self._emit_connection_failed(provider, f"OAuth exchange rejected (HTTP {tok_resp.status_code}).")
            raise IntegrationError(
                IntegrationErrorCode.OAUTH_EXCHANGE_FAILED,
                f"OAuth authorization code exchange failed (HTTP {tok_resp.status_code}).",
                provider=provider.value,
            )

        tok_data: dict[str, Any] = tok_resp.json()
        access_token = str(tok_data.get("access_token") or "").strip()
        if not access_token:
            err_desc = str(tok_data.get("error_description") or tok_data.get("error") or "Missing access_token")
            self._emit_connection_failed(provider, err_desc)
            raise IntegrationError(
                IntegrationErrorCode.OAUTH_EXCHANGE_FAILED,
                f"OAuth exchange returned no access token: {err_desc}",
                provider=provider.value,
            )

        raw_scope = str(tok_data.get("scope") or "").strip()
        granted_scopes = (
            [s.strip() for s in raw_scope.replace(",", " ").split() if s.strip()]
            if raw_scope
            else list(pending.scopes)
        )
        # Prevent silent scope broadening beyond provider allowlist
        disallowed = [s for s in granted_scopes if s not in spec.allowed_scopes]
        if disallowed:
            raise IntegrationError(
                IntegrationErrorCode.INSUFFICIENT_SCOPES,
                f"OAuth provider returned disallowed scopes: {', '.join(disallowed)}",
                provider=provider.value,
            )

        expires_in = tok_data.get("expires_in")
        expires_at = (
            utc_now() + timedelta(seconds=int(expires_in))
            if isinstance(expires_in, (int, float)) and int(expires_in) > 0
            else None
        )
        refresh_token = str(tok_data.get("refresh_token") or "").strip() or None
        token_type = str(tok_data.get("token_type") or "Bearer").strip()

        account_id, display_name, meta = self._fetch_account_profile(
            provider=provider,
            access_token=access_token,
        )

        # Upsert connection row safely keeping encrypted bundle synchronized in DPAPI/test vault
        existing = db.scalar(
            select(IntegrationConnection)
            .options(selectinload(IntegrationConnection.sync_states))
            .where(
                IntegrationConnection.provider == provider.value,
                IntegrationConnection.account_identifier == account_id,
            )
        )
        if existing is None:
            conn_id = uuid.uuid4()
            connection = IntegrationConnection(
                id=conn_id,
                provider=provider.value,
                account_identifier=account_id,
                display_name=display_name,
                connection_status=IntegrationConnectionStatus.CONNECTED.value,
                granted_scopes=granted_scopes,
                connected_at=utc_now(),
                last_health_check_at=utc_now(),
                last_error=None,
                metadata_json=meta,
            )
            db.add(connection)
            resource_map = {
                IntegrationProvider.GMAIL: ["messages", "labels"],
                IntegrationProvider.GOOGLE_CALENDAR: ["calendars", "events"],
                IntegrationProvider.GITHUB: ["repositories", "issues", "pull_requests"],
            }
            for resource_type in resource_map.get(provider, []):
                db.add(
                    IntegrationSyncState(
                        connection_id=conn_id,
                        resource_type=resource_type,
                    )
                )
        else:
            conn_id = existing.id
            connection = existing
            connection.display_name = display_name or connection.display_name
            connection.connection_status = IntegrationConnectionStatus.CONNECTED.value
            connection.granted_scopes = granted_scopes
            connection.connected_at = utc_now()
            connection.last_health_check_at = utc_now()
            connection.last_error = None
            connection.metadata_json = meta

        # Preserve prior refresh_token if Google omitted it on repeat consent unless newly returned
        prior_refresh: str | None = None
        if connection.credential_ref:
            try:
                prior_bundle = self._vault.load_tokens(connection.credential_ref, provider=provider)
                prior_refresh = prior_bundle.refresh_token
            except IntegrationError:
                prior_refresh = None

        bundle = StoredTokenBundle(
            access_token=access_token,
            refresh_token=refresh_token or prior_refresh,
            token_type=token_type,
            expires_at=expires_at,
            scopes=granted_scopes,
        )
        cred_ref = self._vault.save_tokens(
            provider=provider,
            connection_id=conn_id,
            bundle=bundle,
        )
        connection.credential_ref = cred_ref

        try:
            db.commit()
        except Exception:
            db.rollback()
            self._vault.delete_tokens(cred_ref)
            raise

        db.refresh(connection)
        self._events.emit(
            EventType.INTEGRATION_CONNECTED,
            {
                "connection_id": str(connection.id),
                "provider": provider.value,
                "account_identifier": connection.account_identifier,
                "granted_scopes": granted_scopes,
            },
        )
        return connection

    def _fetch_account_profile(
        self,
        *,
        provider: IntegrationProvider,
        access_token: str,
    ) -> tuple[str, str | None, dict[str, Any]]:
        if provider in {IntegrationProvider.GMAIL, IntegrationProvider.GOOGLE_CALENDAR}:
            client: httpx2.Client = self._client_factory(
                "google_oauth",
                base_url="https://www.googleapis.com",
            )
            with client:
                resp = client.get(
                    GOOGLE_USERINFO_ENDPOINT,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
            if resp.status_code != 200:
                raise IntegrationError(
                    IntegrationErrorCode.OAUTH_EXCHANGE_FAILED,
                    f"Could not fetch authenticated Google profile (HTTP {resp.status_code}).",
                    provider=provider.value,
                )
            profile = resp.json()
            email = str(profile.get("email") or "").strip().lower()
            if not email:
                raise IntegrationError(
                    IntegrationErrorCode.OAUTH_EXCHANGE_FAILED,
                    "Google userinfo response did not include an email address.",
                    provider=provider.value,
                )
            display = str(profile.get("name") or email)
            return email, display, {"provider_user_id": str(profile.get("id") or "")}

        gh_client: httpx2.Client = self._client_factory("github", base_url=GITHUB_API_BASE_URL)
        with gh_client:
            resp = gh_client.get(
                f"{GITHUB_API_BASE_URL}/user",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
            )
        if resp.status_code != 200:
            raise IntegrationError(
                IntegrationErrorCode.OAUTH_EXCHANGE_FAILED,
                f"Could not verify authenticated GitHub profile (HTTP {resp.status_code}).",
                provider=provider.value,
            )
        gh_profile = resp.json()
        login = str(gh_profile.get("login") or "").strip().lower()
        if not login:
            raise IntegrationError(
                IntegrationErrorCode.OAUTH_EXCHANGE_FAILED,
                "GitHub user profile omitted login identifier.",
                provider=provider.value,
            )
        display = str(gh_profile.get("name") or login)
        meta: dict[str, Any] = {
            "provider_user_id": str(gh_profile.get("id") or ""),
            "html_url": str(gh_profile.get("html_url") or ""),
        }
        return login, display, meta

    def _emit_connection_failed(self, provider: IntegrationProvider, reason: str) -> None:
        self._events.emit(
            EventType.INTEGRATION_CONNECTION_FAILED,
            {"provider": provider.value, "reason": reason},
        )
