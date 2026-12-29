"""Application settings API endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session, get_pagination_params
from app.schemas.common import PaginatedResponse, PaginationParams
from app.schemas.settings import SettingPutRequest, SettingResponse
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
) -> SettingResponse:
    """Create or update a typed application setting."""
    setting = settings_service.upsert_setting(db, key, payload)
    return SettingResponse.model_validate(setting)
