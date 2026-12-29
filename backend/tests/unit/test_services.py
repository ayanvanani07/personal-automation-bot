"""Unit tests for settings, conversation, and task service layers."""

from uuid import uuid4

import pytest

from app.core.constants import (
    ConversationStatus,
    MessageRole,
    SettingValueType,
    TaskStatus,
)
from app.core.exceptions import (
    ConflictError,
    DomainValidationError,
    InvalidStateTransitionError,
    NotFoundError,
)
from app.schemas.conversation import (
    ConversationCreate,
    ConversationUpdate,
    MessageCreate,
)
from app.schemas.settings import SettingCreate, SettingPutRequest, SettingUpdate
from app.schemas.task import TaskCreate, TaskStepCreate, TaskUpdate
from app.services import conversation_service, settings_service, task_service


@pytest.mark.unit
def test_settings_service_lifecycle(db_session) -> None:
    created = settings_service.create_setting(
        db_session,
        SettingCreate(
            key="app.poll_interval",
            value="15",
            value_type=SettingValueType.INTEGER,
            description="Polling interval in seconds",
        ),
    )
    assert created.key == "app.poll_interval"

    with pytest.raises(ConflictError):
        settings_service.create_setting(
            db_session,
            SettingCreate(key="app.poll_interval", value="30", value_type=SettingValueType.INTEGER),
        )

    fetched = settings_service.get_setting(db_session, "app.poll_interval")
    assert fetched.value == "15"

    updated = settings_service.update_setting(
        db_session,
        "app.poll_interval",
        SettingUpdate(value="30"),
    )
    assert updated.value == "30"

    with pytest.raises(DomainValidationError):
        settings_service.update_setting(
            db_session,
            "app.poll_interval",
            SettingUpdate(value="invalid"),
        )

    upserted = settings_service.upsert_setting(
        db_session,
        "ui.compact_mode",
        SettingPutRequest(value="true", value_type=SettingValueType.BOOLEAN),
    )
    assert upserted.key == "ui.compact_mode"

    items, total = settings_service.list_settings(db_session, limit=10, offset=0)
    assert total == 2
    assert [item.key for item in items] == ["app.poll_interval", "ui.compact_mode"]

    with pytest.raises(NotFoundError):
        settings_service.get_setting(db_session, "missing.setting")


@pytest.mark.unit
def test_conversation_service_messages_chronological_order(db_session) -> None:
    conv = conversation_service.create_conversation(
        db_session,
        ConversationCreate(title="Workspace Triage"),
    )
    assert conv.status == ConversationStatus.ACTIVE.value

    conversation_service.add_message(
        db_session,
        conv.id,
        MessageCreate(role=MessageRole.USER, content="First message"),
    )
    conversation_service.add_message(
        db_session,
        conv.id,
        MessageCreate(
            role=MessageRole.ASSISTANT,
            content="Second message",
            metadata={"model": "none"},
        ),
    )

    messages, total = conversation_service.list_messages(db_session, conv.id)
    assert total == 2
    assert [m.content for m in messages] == ["First message", "Second message"]

    archived = conversation_service.update_conversation(
        db_session,
        conv.id,
        ConversationUpdate(status=ConversationStatus.ARCHIVED),
    )
    assert archived.status == ConversationStatus.ARCHIVED.value

    with pytest.raises(NotFoundError):
        conversation_service.get_conversation(db_session, uuid4())


@pytest.mark.unit
def test_task_service_creation_and_state_transitions(db_session) -> None:
    conv = conversation_service.create_conversation(
        db_session,
        ConversationCreate(title="Automation Plan"),
    )
    task = task_service.create_task(
        db_session,
        TaskCreate(
            title="Inspect Logs",
            conversation_id=conv.id,
            priority=2,
            steps=[
                TaskStepCreate(sequence=2, name="Summarize errors"),
                TaskStepCreate(sequence=1, name="Read log file"),
            ],
        ),
    )
    assert [step.sequence for step in task.steps] == [1, 2]
    assert task.started_at is None
    assert task.completed_at is None

    # Disallowed jump directly from pending to completed
    with pytest.raises(InvalidStateTransitionError):
        task_service.update_task(db_session, task.id, TaskUpdate(status=TaskStatus.COMPLETED))

    running = task_service.update_task(db_session, task.id, TaskUpdate(status=TaskStatus.RUNNING))
    assert running.status == TaskStatus.RUNNING.value
    assert running.started_at is not None

    completed = task_service.update_task(db_session, task.id, TaskUpdate(status=TaskStatus.COMPLETED))
    assert completed.status == TaskStatus.COMPLETED.value
    assert completed.completed_at is not None

    # Terminal state cannot transition back to running
    with pytest.raises(InvalidStateTransitionError):
        task_service.update_task(db_session, task.id, TaskUpdate(status=TaskStatus.RUNNING))

    with pytest.raises(NotFoundError):
        task_service.create_task(
            db_session,
            TaskCreate(title="Orphan", conversation_id=uuid4()),
        )
