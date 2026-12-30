"""Conversation and message persistence API endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session, get_pagination_params
from app.core.constants import ConversationStatus
from app.schemas.common import PaginatedResponse, PaginationParams
from app.schemas.conversation import (
    ConversationCreate,
    ConversationResponse,
    ConversationUpdate,
    MessageResponse,
)
from app.services import conversation_service

router = APIRouter()


@router.post(
    "",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create conversation",
)
def create_conversation(
    payload: ConversationCreate,
    db: Annotated[Session, Depends(get_db_session)],
) -> ConversationResponse:
    """Create a new persistent conversation thread."""
    conversation = conversation_service.create_conversation(db, payload)
    return ConversationResponse.model_validate(conversation)


@router.get(
    "",
    response_model=PaginatedResponse[ConversationResponse],
    summary="List conversations",
)
def list_conversations(
    db: Annotated[Session, Depends(get_db_session)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    conversation_status: Annotated[ConversationStatus | None, Query(alias="status")] = None,
) -> PaginatedResponse[ConversationResponse]:
    """List conversations with optional status filtering and pagination."""
    items, total = conversation_service.list_conversations(
        db,
        status=conversation_status,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse[ConversationResponse](
        items=[ConversationResponse.model_validate(item) for item in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get(
    "/{conversation_id}",
    response_model=ConversationResponse,
    summary="Get conversation",
)
def get_conversation(
    conversation_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
) -> ConversationResponse:
    """Retrieve conversation metadata by ID."""
    conversation = conversation_service.get_conversation(db, conversation_id)
    return ConversationResponse.model_validate(conversation)


@router.patch(
    "/{conversation_id}",
    response_model=ConversationResponse,
    summary="Update conversation",
)
def update_conversation(
    conversation_id: UUID,
    payload: ConversationUpdate,
    db: Annotated[Session, Depends(get_db_session)],
) -> ConversationResponse:
    """Update conversation title or status metadata."""
    conversation = conversation_service.update_conversation(db, conversation_id, payload)
    return ConversationResponse.model_validate(conversation)


@router.get(
    "/{conversation_id}/messages",
    response_model=PaginatedResponse[MessageResponse],
    summary="List conversation messages",
)
def list_conversation_messages(
    conversation_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
) -> PaginatedResponse[MessageResponse]:
    """List messages in a conversation in chronological order."""
    items, total = conversation_service.list_messages(
        db,
        conversation_id,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse[MessageResponse](
        items=[MessageResponse.model_validate(item) for item in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.post(
    "/{conversation_id}/clear",
    summary="Clear conversation messages and unexecuted draft plans",
)
def clear_conversation_endpoint(
    conversation_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
) -> dict[str, object]:
    """Clear conversation chat timeline cleanly without destroying execution records."""
    deleted_messages = conversation_service.clear_conversation(db, conversation_id)
    return {
        "cleared": True,
        "conversation_id": str(conversation_id),
        "deleted_messages": deleted_messages,
    }


@router.delete(
    "/{conversation_id}",
    summary="Delete or safely archive a conversation thread",
)
def delete_conversation_endpoint(
    conversation_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
) -> dict[str, object]:
    """Delete unexecuted conversation cleanly, or clear & archive when linked to execution history."""
    deleted, archived, message = conversation_service.delete_conversation(db, conversation_id)
    return {
        "deleted": deleted,
        "archived": archived,
        "conversation_id": str(conversation_id),
        "message": message,
    }
