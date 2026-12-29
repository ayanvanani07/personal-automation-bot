"""Pydantic schemas for application settings."""

import json
import re
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.constants import SENSITIVE_KEY_MARKERS, SettingValueType

_SETTING_KEY_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,119}$")


def validate_setting_key(key: str) -> str:
    """Validate setting key naming rules and block credential-like keys."""
    stripped = key.strip()
    if not _SETTING_KEY_PATTERN.match(stripped):
        raise ValueError(
            "Setting key must be 1-120 characters of letters, digits, '.', '_', or '-'."
        )
    lowered = stripped.lower()
    if any(marker in lowered for marker in SENSITIVE_KEY_MARKERS):
        raise ValueError(
            "Plaintext secrets and credentials cannot be stored in application settings."
        )
    return stripped


def validate_typed_setting_value(
    value: str | None,
    value_type: SettingValueType,
) -> str | None:
    """Validate that a setting string value parses according to value_type."""
    if value is None:
        return None
    if value_type == SettingValueType.INTEGER:
        int(value)
    elif value_type == SettingValueType.FLOAT:
        float(value)
    elif value_type == SettingValueType.BOOLEAN:
        if value.strip().lower() not in {"true", "false", "1", "0", "yes", "no"}:
            raise ValueError("Boolean setting value must be true/false/1/0/yes/no.")
    elif value_type == SettingValueType.JSON:
        json.loads(value)
    return value


class SettingCreate(BaseModel):
    """Schema for creating a new typed setting."""

    key: str = Field(..., min_length=1, max_length=120)
    value: str | None = Field(default=None, max_length=10000)
    value_type: SettingValueType = SettingValueType.STRING
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("key")
    @classmethod
    def _check_key(cls, value: str) -> str:
        return validate_setting_key(value)

    @model_validator(mode="after")
    def _check_typed_value(self) -> "SettingCreate":
        validate_typed_setting_value(self.value, self.value_type)
        return self


class SettingUpdate(BaseModel):
    """Schema for updating an existing setting."""

    value: str | None = Field(default=None, max_length=10000)
    value_type: SettingValueType | None = None
    description: str | None = Field(default=None, max_length=1000)


class SettingPutRequest(BaseModel):
    """Schema for PUT /settings/{key} create-or-update requests."""

    value: str | None = Field(default=None, max_length=10000)
    value_type: SettingValueType = SettingValueType.STRING
    description: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _check_typed_value(self) -> "SettingPutRequest":
        validate_typed_setting_value(self.value, self.value_type)
        return self


class SettingResponse(BaseModel):
    """Serialized application setting response."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    key: str
    value: str | None
    value_type: SettingValueType
    description: str | None
    created_at: datetime
    updated_at: datetime


class CredentialUpsertRequest(BaseModel):
    """Write-only payload for storing an encrypted credential."""

    value: str = Field(..., min_length=1, max_length=10000)


class CredentialMaskedResponse(BaseModel):
    """Masked credential summary (never exposes plaintext secret)."""

    key: str
    masked_preview: str = "••••••••"

