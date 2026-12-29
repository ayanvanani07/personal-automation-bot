"""Service layer for persistent conversations and chronological messages."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import ConversationStatus
from app.core.exceptions import NotFoundError
from app.models.conversation import Conversation
from app.models.message import Message
from app.schemas.conversation import (
    ConversationCreate,
    ConversationUpdate,
    MessageCreate,
)
from app.utils.datetime_utils import utc_now


def create_conversation(db: Session, payload: ConversationCreate) -> Conversation:
    """Create a new conversation thread."""
    conversation = Conversation(
        title=payload.title,
        status=payload.status.value,
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


def get_conversation(db: Session, conversation_id: UUID) -> Conversation:
    """Retrieve a conversation by ID or raise NotFoundError."""
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise NotFoundError("Conversation", conversation_id)
    return conversation


def list_conversations(
    db: Session,
    *,
    status: ConversationStatus | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Conversation], int]:
    """List conversations ordered by most recently updated."""
    count_stmt = select(func.count()).select_from(Conversation)
    items_stmt = select(Conversation)

    if status is not None:
        count_stmt = count_stmt.where(Conversation.status == status.value)
        items_stmt = items_stmt.where(Conversation.status == status.value)

    total = db.scalar(count_stmt) or 0
    items = list(
        db.scalars(
            items_stmt.order_by(Conversation.updated_at.desc(), Conversation.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return items, int(total)


def update_conversation(
    db: Session,
    conversation_id: UUID,
    payload: ConversationUpdate,
) -> Conversation:
    """Update conversation title or status metadata."""
    conversation = get_conversation(db, conversation_id)
    fields = payload.model_fields_set

    if "title" in fields and payload.title is not None:
        conversation.title = payload.title
    if "status" in fields and payload.status is not None:
        conversation.status = payload.status.value
    conversation.updated_at = utc_now()

    db.commit()
    db.refresh(conversation)
    return conversation


def add_message(
    db: Session,
    conversation_id: UUID,
    payload: MessageCreate,
) -> Message:
    """Persist a message inside an existing conversation and update conversation timestamp."""
    conversation = get_conversation(db, conversation_id)
    now = utc_now()

    message = Message(
        conversation_id=conversation.id,
        role=payload.role.value,
        content=payload.content,
        metadata_json=payload.metadata,
        created_at=now,
    )
    conversation.updated_at = now
    db.add(message)
    db.commit()
    db.refresh(message)
    return message


def list_messages(
    db: Session,
    conversation_id: UUID,
    *,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Message], int]:
    """Retrieve messages for a conversation in chronological order."""
    get_conversation(db, conversation_id)

    total = (
        db.scalar(
            select(func.count())
            .select_from(Message)
            .where(Message.conversation_id == conversation_id)
        )
        or 0
    )
    items = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return items, int(total)
