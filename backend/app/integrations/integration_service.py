"""Application service exposing integration overview, connection details, and lifecycle."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.constants import (
    IntegrationConnectionStatus,
    IntegrationErrorCode,
    IntegrationProvider,
)
from app.integrations.exceptions import IntegrationError
from app.integrations.integration_config import (
    get_provider_spec,
    resolve_oauth_client_credentials,
)
from app.integrations.integration_manager import IntegrationManager
from app.integrations.schemas import (
    IntegrationConnectionResponse,
    IntegrationDisconnectResponse,
    IntegrationHealthResponse,
    IntegrationOverviewResponse,
    IntegrationProviderSummary,
    OAuthStartRequest,
    OAuthStartResponse,
)
from app.models.integration import IntegrationConnection


class IntegrationService:
    """Coordinate integration queries, OAuth starts/callbacks, disconnect, and reconnect checks."""

    def __init__(self, *, manager: IntegrationManager) -> None:
        self._manager = manager

    def list_overview(self, db: Session) -> IntegrationOverviewResponse:
        connections = list(
            db.scalars(
                select(IntegrationConnection)
                .options(selectinload(IntegrationConnection.sync_states))
                .order_by(IntegrationConnection.provider.asc(), IntegrationConnection.created_at.desc())
            ).all()
        )
        by_provider: dict[str, list[IntegrationConnectionResponse]] = {
            p.value: [] for p in IntegrationProvider
        }
        for row in connections:
            by_provider.setdefault(row.provider, []).append(
                IntegrationConnectionResponse.model_validate(row)
            )

        provider_summaries: list[IntegrationProviderSummary] = []
        for adapter in self._manager.registry.list_adapters():
            spec = get_provider_spec(adapter.provider)
            cid, csecret, _ = resolve_oauth_client_credentials(
                self._manager.settings, adapter.provider
            )
            provider_conns = by_provider.get(adapter.provider.value, [])
            connected_count = sum(
                1
                for c in provider_conns
                if c.connection_status == IntegrationConnectionStatus.CONNECTED
            )
            tool_names = [t.definition.name for t in adapter.build_tools(self._manager)]
            provider_summaries.append(
                IntegrationProviderSummary(
                    provider=adapter.provider,
                    display_name=adapter.display_name,
                    description=adapter.description,
                    oauth_configured=bool(cid and csecret),
                    default_scopes=list(spec.default_scopes),
                    allowed_scopes=list(spec.allowed_scopes),
                    available_tools=tool_names,
                    connection_count=len(provider_conns),
                    connected_count=connected_count,
                    connections=provider_conns,
                )
            )

        total_conns = len(connections)
        connected_total = sum(p.connected_count for p in provider_summaries)
        return IntegrationOverviewResponse(
            providers=provider_summaries,
            total_connections=total_conns,
            connected_accounts=connected_total,
        )

    def get_provider_details(
        self,
        db: Session,
        provider: IntegrationProvider,
    ) -> IntegrationProviderSummary:
        overview = self.list_overview(db)
        for item in overview.providers:
            if item.provider == provider:
                return item
        raise IntegrationError(
            IntegrationErrorCode.INTEGRATION_NOT_FOUND,
            f"Provider '{provider.value}' was not found.",
            provider=provider.value,
        )

    def get_connection(self, db: Session, connection_id: UUID) -> IntegrationConnection:
        conn = db.scalar(
            select(IntegrationConnection)
            .options(selectinload(IntegrationConnection.sync_states))
            .where(IntegrationConnection.id == connection_id)
        )
        if conn is None:
            raise IntegrationError(
                IntegrationErrorCode.CONNECTION_NOT_FOUND,
                f"Integration connection '{connection_id}' was not found.",
            )
        return conn

    def check_provider_health(
        self,
        db: Session,
        provider: IntegrationProvider,
        *,
        connection_id: UUID | None = None,
    ) -> list[IntegrationHealthResponse]:
        if connection_id is not None:
            conn = self.get_connection(db, connection_id)
            if conn.provider != provider.value:
                raise IntegrationError(
                    IntegrationErrorCode.ACCOUNT_OWNERSHIP_MISMATCH,
                    f"Connection '{connection_id}' does not belong to '{provider.value}'.",
                    provider=provider.value,
                )
            return [self._manager.health.check_connection_health(db, conn)]

        rows = list(
            db.scalars(
                select(IntegrationConnection)
                .where(IntegrationConnection.provider == provider.value)
                .order_by(IntegrationConnection.created_at.desc())
            ).all()
        )
        if not rows:
            from app.utils.datetime_utils import utc_now

            return [
                IntegrationHealthResponse(
                    provider=provider,
                    connection_id=None,
                    healthy=False,
                    status=IntegrationConnectionStatus.DISCONNECTED,
                    checked_at=utc_now(),
                    latency_ms=0.0,
                    message=f"No '{provider.value}' account connected.",
                )
            ]
        return [self._manager.health.check_connection_health(db, row) for row in rows]

    def disconnect_connection(
        self,
        db: Session,
        *,
        provider: IntegrationProvider,
        connection_id: UUID,
    ) -> IntegrationDisconnectResponse:
        conn = self.get_connection(db, connection_id)
        if conn.provider != provider.value:
            raise IntegrationError(
                IntegrationErrorCode.ACCOUNT_OWNERSHIP_MISMATCH,
                f"Connection '{connection_id}' does not belong to '{provider.value}'.",
                provider=provider.value,
            )
        revoked_upstream = self._manager.tokens.revoke_and_clear_tokens(db, conn)
        return IntegrationDisconnectResponse(
            disconnected=True,
            revoked_upstream=revoked_upstream,
            connection_id=conn.id,
            provider=provider,
            account_identifier=conn.account_identifier,
        )

    def start_reconnect(
        self,
        db: Session,
        *,
        provider: IntegrationProvider,
        connection_id: UUID | None = None,
        payload: OAuthStartRequest | None = None,
    ) -> OAuthStartResponse:
        scopes: list[str] | None = payload.scopes if payload else None
        if connection_id is not None and scopes is None:
            conn = self.get_connection(db, connection_id)
            if conn.provider != provider.value:
                raise IntegrationError(
                    IntegrationErrorCode.ACCOUNT_OWNERSHIP_MISMATCH,
                    f"Connection '{connection_id}' does not belong to '{provider.value}'.",
                    provider=provider.value,
                )
            if conn.granted_scopes:
                scopes = list(conn.granted_scopes)
        return self._manager.oauth.start_oauth(
            provider,
            requested_scopes=scopes,
            redirect_uri_override=payload.redirect_uri if payload else None,
            origin=payload.origin if payload else None,
            db=db,
        )
