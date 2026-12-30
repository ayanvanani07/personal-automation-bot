"""Encrypted integration token vault reusing the centralized DPAPI CredentialManager."""

import json
from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.constants import IntegrationErrorCode, IntegrationProvider
from app.integrations.exceptions import IntegrationError
from app.security.credential_manager import CredentialManager


class StoredTokenBundle(BaseModel):
    """Secret OAuth token bundle serialized solely inside the encrypted credential vault."""

    access_token: str = Field(..., repr=False)
    refresh_token: str | None = Field(default=None, repr=False)
    token_type: str = "Bearer"
    expires_at: datetime | None = None
    scopes: list[str] = Field(default_factory=list)


class IntegrationCredentialVault:
    """Read, rotate, and delete OAuth token bundles in the single DPAPI CredentialManager."""

    def __init__(self, credential_manager: CredentialManager) -> None:
        self._vault = credential_manager

    @staticmethod
    def build_key(provider: IntegrationProvider, connection_id: UUID) -> str:
        return f"integration.{provider.value}.{connection_id}"

    def save_tokens(
        self,
        *,
        provider: IntegrationProvider,
        connection_id: UUID,
        bundle: StoredTokenBundle,
    ) -> str:
        key = self.build_key(provider, connection_id)
        payload = bundle.model_dump(mode="json")
        self._vault.set_secret(key, json.dumps(payload, separators=(",", ":")))
        return key

    def load_tokens(
        self,
        credential_ref: str,
        *,
        provider: IntegrationProvider,
    ) -> StoredTokenBundle:
        raw = self._vault.get_secret(credential_ref)
        if not raw:
            raise IntegrationError(
                IntegrationErrorCode.TOKEN_REVOKED,
                "Encrypted credentials for this integration connection are missing or revoked.",
                provider=provider.value,
            )
        try:
            data = json.loads(raw)
            parsed = StoredTokenBundle.model_validate(data)
        except Exception as exc:
            raise IntegrationError(
                IntegrationErrorCode.INVALID_REQUEST,
                "Stored integration credential payload is malformed.",
                provider=provider.value,
            ) from exc

        if parsed.expires_at is not None and parsed.expires_at.tzinfo is None:
            parsed.expires_at = parsed.expires_at.replace(tzinfo=UTC)
        return parsed

    def delete_tokens(self, credential_ref: str | None) -> bool:
        if not credential_ref:
            return False
        return self._vault.delete_secret(credential_ref)
