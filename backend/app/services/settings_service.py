"""Service layer for non-secret typed application settings."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import SettingValueType
from app.core.exceptions import ConflictError, DomainValidationError, NotFoundError
from app.models.app_setting import AppSetting
from app.schemas.settings import (
    SettingCreate,
    SettingPutRequest,
    SettingUpdate,
    validate_setting_key,
    validate_typed_setting_value,
)
from app.utils.datetime_utils import utc_now


def create_setting(db: Session, payload: SettingCreate) -> AppSetting:
    """Create a new application setting, preventing duplicate keys."""
    normalized_key = validate_setting_key(payload.key)
    existing = db.scalar(select(AppSetting).where(AppSetting.key == normalized_key))
    if existing is not None:
        raise ConflictError(
            f"Setting '{normalized_key}' already exists.",
            details={"key": normalized_key},
        )

    setting = AppSetting(
        key=normalized_key,
        value=payload.value,
        value_type=payload.value_type.value,
        description=payload.description,
    )
    db.add(setting)
    db.commit()
    db.refresh(setting)
    return setting


def get_setting(db: Session, key: str) -> AppSetting:
    """Retrieve a setting by unique key or raise NotFoundError."""
    normalized_key = key.strip()
    setting = db.scalar(select(AppSetting).where(AppSetting.key == normalized_key))
    if setting is None:
        raise NotFoundError("Setting", normalized_key)
    return setting


def list_settings(
    db: Session,
    *,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[AppSetting], int]:
    """Retrieve paginated application settings ordered alphabetically by key."""
    total = db.scalar(select(func.count()).select_from(AppSetting)) or 0
    items = list(
        db.scalars(
            select(AppSetting)
            .order_by(AppSetting.key.asc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return items, int(total)


def update_setting(db: Session, key: str, payload: SettingUpdate) -> AppSetting:
    """Update an existing setting and validate its typed value."""
    setting = get_setting(db, key)
    fields = payload.model_fields_set

    target_type = (
        payload.value_type
        if "value_type" in fields and payload.value_type is not None
        else SettingValueType(setting.value_type)
    )
    target_value = payload.value if "value" in fields else setting.value

    try:
        validate_typed_setting_value(target_value, target_type)
    except ValueError as exc:
        raise DomainValidationError(str(exc), details={"key": setting.key}) from exc

    setting.value_type = target_type.value
    if "value" in fields:
        setting.value = payload.value
    if "description" in fields:
        setting.description = payload.description
    setting.updated_at = utc_now()

    db.commit()
    db.refresh(setting)
    return setting


def upsert_setting(db: Session, key: str, payload: SettingPutRequest) -> AppSetting:
    """Create or update a setting by key with credential-key protection."""
    try:
        normalized_key = validate_setting_key(key)
    except ValueError as exc:
        raise DomainValidationError(str(exc), details={"key": key}) from exc

    existing = db.scalar(select(AppSetting).where(AppSetting.key == normalized_key))
    if existing is None:
        setting = AppSetting(
            key=normalized_key,
            value=payload.value,
            value_type=payload.value_type.value,
            description=payload.description,
        )
        db.add(setting)
    else:
        existing.value = payload.value
        existing.value_type = payload.value_type.value
        if "description" in payload.model_fields_set:
            existing.description = payload.description
        existing.updated_at = utc_now()
        setting = existing

    db.commit()
    db.refresh(setting)
    return setting
