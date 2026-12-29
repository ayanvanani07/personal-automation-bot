"""Unit tests for ORM model defaults and Pydantic schema validation."""

from datetime import UTC
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.constants import (
    ApprovalStatus,
    ConversationStatus,
    LogLevel,
    MessageRole,
    SettingValueType,
    TaskStatus,
    TaskStepStatus,
    ToolCategory,
    TriggerType,
)
from app.models import (
    Approval,
    AppSetting,
    Conversation,
    ExecutionLog,
    Message,
    Schedule,
    Task,
    TaskStep,
    Tool,
    Workflow,
)
from app.schemas.conversation import ConversationCreate, MessageCreate, MessageResponse
from app.schemas.settings import SettingCreate
from app.schemas.task import TaskCreate, TaskStepCreate


@pytest.mark.unit
def test_model_instantiation_defaults() -> None:
    setting = AppSetting(key="ui.theme", value="dark")
    assert setting.value_type == SettingValueType.STRING.value

    conversation = Conversation(title="Morning Check")
    assert conversation.status == ConversationStatus.ACTIVE.value

    task = Task(title="Organize Downloads")
    assert task.status == TaskStatus.PENDING.value
    assert task.priority == 5

    step = TaskStep(task_id=uuid4(), sequence=1, name="Scan directory")
    assert step.status == TaskStepStatus.PENDING.value

    approval = Approval(
        task_id=uuid4(),
        action_type="file_delete",
        target="C:/temp/old.log",
        parameters_snapshot={"path": "C:/temp/old.log"},
    )
    assert approval.status == ApprovalStatus.PENDING.value

    log = ExecutionLog(event_type="task.created", message="Created task")
    assert log.level == LogLevel.INFO.value

    tool = Tool(name="file_reader", category=ToolCategory.FILESYSTEM.value)
    assert tool.enabled is True

    workflow = Workflow(name="daily_briefing", definition={"steps": []})
    assert workflow.enabled is True

    schedule = Schedule(
        workflow_id=uuid4(),
        name="weekday_morning",
        trigger_configuration={"cron": "0 8 * * 1-5"},
    )
    assert schedule.trigger_type == TriggerType.CRON.value
    assert schedule.enabled is True


@pytest.mark.unit
def test_setting_schema_validates_types_and_blocks_secrets() -> None:
    valid_int = SettingCreate(key="scheduler.max_jobs", value="10", value_type=SettingValueType.INTEGER)
    assert valid_int.value == "10"

    valid_json = SettingCreate(
        key="ui.sidebar",
        value='{"collapsed": false}',
        value_type=SettingValueType.JSON,
    )
    assert valid_json.value_type == SettingValueType.JSON

    with pytest.raises(ValidationError):
        SettingCreate(key="scheduler.max_jobs", value="not-an-int", value_type=SettingValueType.INTEGER)

    with pytest.raises(ValidationError):
        SettingCreate(key="openai_api_key", value="sk-12345")

    with pytest.raises(ValidationError):
        SettingCreate(key="github.token", value="ghp_secret")


@pytest.mark.unit
def test_conversation_and_message_schema_validation() -> None:
    conv = ConversationCreate(title="  Daily Ops  ")
    assert conv.title == "Daily Ops"

    with pytest.raises(ValidationError):
        ConversationCreate(title="   ")

    with pytest.raises(ValidationError):
        MessageCreate(role=MessageRole.USER, content="   ")


@pytest.mark.unit
def test_message_response_maps_metadata_json_from_orm(db_session) -> None:
    conv = Conversation(title="Metadata Check")
    db_session.add(conv)
    db_session.flush()

    msg = Message(
        conversation_id=conv.id,
        role=MessageRole.ASSISTANT.value,
        content="Ready.",
        metadata_json={"source": "unit-test"},
    )
    db_session.add(msg)
    db_session.commit()
    db_session.refresh(msg)

    assert msg.created_at.tzinfo == UTC
    serialized = MessageResponse.model_validate(msg)
    assert serialized.metadata == {"source": "unit-test"}


@pytest.mark.unit
def test_task_schema_validates_priority_and_unique_step_sequences() -> None:
    with pytest.raises(ValidationError):
        TaskCreate(title="Invalid priority", priority=11)

    with pytest.raises(ValidationError):
        TaskCreate(
            title="Duplicate steps",
            steps=[
                TaskStepCreate(sequence=1, name="Step A"),
                TaskStepCreate(sequence=1, name="Step B"),
            ],
        )
