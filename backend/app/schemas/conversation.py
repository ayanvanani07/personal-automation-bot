"""Pydantic schemas for conversations and messages."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import ConversationStatus, MessageRole


class ConversationCreate(BaseModel):
    """Schema for creating a conversation thread."""

    title: str = Field(..., min_length=1, max_length=255)
    status: ConversationStatus = ConversationStatus.ACTIVE

    @field_validator("title")
    @classmethod
    def _normalize_title(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Conversation title cannot be blank.")
        return stripped


class ConversationUpdate(BaseModel):
    """Schema for updating conversation metadata."""

    title: str | None = Field(default=None, min_length=1, max_length=255)
    status: ConversationStatus | None = None

    @field_validator("title")
    @classmethod
    def _normalize_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Conversation title cannot be blank.")
        return stripped


class ConversationResponse(BaseModel):
    """Serialized conversation response."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    status: ConversationStatus
    created_at: datetime
    updated_at: datetime


class MessageCreate(BaseModel):
    """Schema for persisting a conversation message."""

    role: MessageRole
    content: str = Field(..., min_length=1, max_length=50000)
    metadata: dict[str, Any] | None = None

    @field_validator("content")
    @classmethod
    def _normalize_content(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Message content cannot be blank.")
        return stripped


class MessageResponse(BaseModel):
    """Serialized conversation message response."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    conversation_id: UUID
    role: MessageRole
    content: str
    metadata: dict[str, Any] | None = Field(default=None, validation_alias="metadata_json")
    created_at: datetime
