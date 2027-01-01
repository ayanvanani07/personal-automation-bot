"""Application settings and encrypted credential vault API endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.ai import AIProviderManager
from app.ai.services import provider_status_service
from app.api.dependencies import (
    get_ai_provider_manager,
    get_credential_manager,
    get_db_session,
    get_event_manager,
    get_pagination_params,
)
from app.core.exceptions import NotFoundError
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.schemas.common import PaginatedResponse, PaginationParams
from app.schemas.settings import (
    CredentialMaskedResponse,
    CredentialUpsertRequest,
    SettingPutRequest,
    SettingResponse,
)
from app.security.credential_manager import CredentialManager
from app.services import settings_service

router = APIRouter()


@router.get("", response_model=PaginatedResponse[SettingResponse], summary="List settings")
def list_settings(
    db: Annotated[Session, Depends(get_db_session)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
) -> PaginatedResponse[SettingResponse]:
    """Retrieve paginated non-secret application settings."""
    items, total = settings_service.list_settings(
        db,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse[SettingResponse](
        items=[SettingResponse.model_validate(item) for item in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get(
    "/credentials",
    response_model=list[CredentialMaskedResponse],
    summary="List encrypted credential keys",
)
def list_credentials(
    credential_manager: Annotated[CredentialManager, Depends(get_credential_manager)],
) -> list[CredentialMaskedResponse]:
    """List stored credential key identifiers with masked previews only."""
    return [CredentialMaskedResponse(**entry) for entry in credential_manager.list_masked()]


@router.put(
    "/credentials/{key}",
    response_model=CredentialMaskedResponse,
    summary="Store encrypted credential",
)
def put_credential(
    key: str,
    payload: CredentialUpsertRequest,
    db: Annotated[Session, Depends(get_db_session)],
    credential_manager: Annotated[CredentialManager, Depends(get_credential_manager)],
    ai_manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> CredentialMaskedResponse:
    """Encrypt and store a credential without returning or logging its secret value."""
    stored_key = credential_manager.set_secret(key, payload.value)
    provider_status_service.sync_provider_after_credential_change(
        db,
        ai_manager,
        stored_key,
        deleted=False,
        event_manager=event_manager,
    )
    return CredentialMaskedResponse(key=stored_key)


@router.delete(
    "/credentials/{key}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete stored credential",
)
def delete_credential(
    key: str,
    db: Annotated[Session, Depends(get_db_session)],
    credential_manager: Annotated[CredentialManager, Depends(get_credential_manager)],
    ai_manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> None:
    """Remove an encrypted credential by key."""
    if not credential_manager.delete_secret(key):
        raise NotFoundError("Credential", key)
    provider_status_service.sync_provider_after_credential_change(
        db,
        ai_manager,
        key,
        deleted=True,
        event_manager=event_manager,
    )


@router.get("/{key}", response_model=SettingResponse, summary="Get setting by key")
def get_setting(
    key: str,
    db: Annotated[Session, Depends(get_db_session)],
) -> SettingResponse:
    """Retrieve a single application setting by key."""
    setting = settings_service.get_setting(db, key)
    return SettingResponse.model_validate(setting)


@router.put("/{key}", response_model=SettingResponse, summary="Create or update setting")
def put_setting(
    key: str,
    payload: SettingPutRequest,
    db: Annotated[Session, Depends(get_db_session)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> SettingResponse:
    """Create or update a typed application setting."""
    setting = settings_service.upsert_setting(db, key, payload)
    event_manager.publish_sync(
        EventType.SETTING_UPDATED,
        {"key": setting.key, "value_type": setting.value_type},
    )
    return SettingResponse.model_validate(setting)
