"""Integration tests for Alembic migrations, pre-Alembic safety, and ORM constraints."""

from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.constants import LogLevel, MessageRole, ToolCategory
from app.database.base import Base
from app.database.initialization import build_alembic_config, initialize_database
from app.models import (
    Approval,
    Conversation,
    ExecutionLog,
    Message,
    Schedule,
    Task,
    TaskStep,
    Tool,
    Workflow,
)
from app.schemas.conversation import ConversationCreate, MessageCreate
from app.schemas.task import TaskCreate, TaskStepCreate
from app.services import conversation_service, task_service

EXPECTED_TABLES = {
    "ai_plan_steps",
    "ai_plans",
    "ai_provider_configs",
    "alembic_version",
    "app_settings",
    "approvals",
    "automation_execution_steps",
    "automation_executions",
    "browser_sessions",
    "conversations",
    "execution_logs",
    "integration_connections",
    "integration_idempotency_keys",
    "integration_sync_states",
    "memories",
    "memory_access_logs",
    "messages",
    "oauth_pending_states",
    "schedule_executions",
    "schedules",
    "task_steps",
    "tasks",
    "tools",
    "windows_application_definitions",
    "workflow_feedback",
    "workflow_patterns",
    "workflow_recommendations",
    "workflows",
}


@pytest.mark.integration
def test_alembic_upgrade_downgrade_roundtrip(tmp_path: Path) -> None:
    db_path = tmp_path / "alembic_cycle.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = build_alembic_config(db_url)

    command.upgrade(cfg, "head")
    engine = create_engine(db_url)
    try:
        tables_after_upgrade = set(inspect(engine).get_table_names())
        assert EXPECTED_TABLES.issubset(tables_after_upgrade)
    finally:
        engine.dispose()

    command.downgrade(cfg, "-1")
    engine = create_engine(db_url)
    try:
        tables_after_step_down = set(inspect(engine).get_table_names())
        assert "oauth_pending_states" not in tables_after_step_down
        assert "integration_idempotency_keys" not in tables_after_step_down
        assert "memories" in tables_after_step_down
    finally:
        engine.dispose()

    command.downgrade(cfg, "-1")
    engine = create_engine(db_url)
    try:
        tables_after_step_down = set(inspect(engine).get_table_names())
        assert "memories" not in tables_after_step_down
        assert "memory_access_logs" not in tables_after_step_down
        assert "workflow_patterns" not in tables_after_step_down
        assert "workflow_recommendations" not in tables_after_step_down
        assert "workflow_feedback" not in tables_after_step_down
        assert "integration_connections" in tables_after_step_down
    finally:
        engine.dispose()

    command.downgrade(cfg, "-1")
    engine = create_engine(db_url)
    try:
        tables_after_step_down = set(inspect(engine).get_table_names())
        assert "integration_sync_states" not in tables_after_step_down
        assert "integration_connections" not in tables_after_step_down
        assert "schedule_executions" in tables_after_step_down
    finally:
        engine.dispose()

    command.downgrade(cfg, "-1")
    engine = create_engine(db_url)
    try:
        tables_after_step_down = set(inspect(engine).get_table_names())
        assert "schedule_executions" not in tables_after_step_down
        assert "browser_sessions" in tables_after_step_down
    finally:
        engine.dispose()

    command.downgrade(cfg, "-1")
    engine = create_engine(db_url)
    try:
        tables_after_step_down = set(inspect(engine).get_table_names())
        assert "browser_sessions" not in tables_after_step_down
        assert "windows_application_definitions" in tables_after_step_down
    finally:
        engine.dispose()

    command.downgrade(cfg, "-1")
    engine = create_engine(db_url)
    try:
        tables_after_step_down = set(inspect(engine).get_table_names())
        assert "windows_application_definitions" not in tables_after_step_down
        assert "automation_executions" in tables_after_step_down
    finally:
        engine.dispose()

    command.downgrade(cfg, "-1")
    engine = create_engine(db_url)
    try:
        tables_after_step_down = set(inspect(engine).get_table_names())
        assert "automation_executions" not in tables_after_step_down
        assert "automation_execution_steps" not in tables_after_step_down
        assert "ai_plans" in tables_after_step_down
    finally:
        engine.dispose()

    command.downgrade(cfg, "-1")
    engine = create_engine(db_url)
    try:
        tables_after_step_down = set(inspect(engine).get_table_names())
        assert "ai_plans" not in tables_after_step_down
        assert "ai_plan_steps" not in tables_after_step_down
        assert "ai_provider_configs" in tables_after_step_down
    finally:
        engine.dispose()

    command.downgrade(cfg, "-1")
    engine = create_engine(db_url)
    try:
        tables_after_step_down = set(inspect(engine).get_table_names())
        assert "ai_provider_configs" not in tables_after_step_down
        assert "approvals" in tables_after_step_down
    finally:
        engine.dispose()

    command.downgrade(cfg, "-1")
    engine = create_engine(db_url)
    try:
        cols_after_step_down = {c["name"] for c in inspect(engine).get_columns("approvals")}
        assert "consumed_at" not in cols_after_step_down
    finally:
        engine.dispose()

    command.downgrade(cfg, "base")
    engine = create_engine(db_url)
    try:
        tables_after_downgrade = set(inspect(engine).get_table_names())
        assert tables_after_downgrade <= {"alembic_version"}
    finally:
        engine.dispose()

    command.upgrade(cfg, "head")
    engine = create_engine(db_url)
    try:
        tables_after_reupgrade = set(inspect(engine).get_table_names())
        assert EXPECTED_TABLES.issubset(tables_after_reupgrade)
    finally:
        engine.dispose()


@pytest.mark.integration
def test_pre_alembic_database_is_migrated_without_losing_data(tmp_path: Path) -> None:
    storage_root = tmp_path / "storage"
    db_path = storage_root / "database" / "legacy.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{db_path.as_posix()}"

    # Simulate an older pre-Alembic database with partial tables and existing rows
    legacy_engine = create_engine(db_url)
    try:
        Base.metadata.create_all(
            bind=legacy_engine,
            tables=[Base.metadata.tables["app_settings"]],
        )
        with legacy_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO app_settings (id, key, value, value_type, created_at, updated_at) "
                    "VALUES (:id, :key, :value, 'string', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
                ),
                {"id": uuid4().hex, "key": "legacy.flag", "value": "preserved"},
            )
    finally:
        legacy_engine.dispose()

    settings = Settings(
        app_env="test",
        debug=False,
        storage_dir=storage_root,
        database_url=db_url,
        auto_run_migrations=True,
    )
    migrated_engine = initialize_database(settings)
    tables = set(inspect(migrated_engine).get_table_names())
    assert EXPECTED_TABLES.issubset(tables)

    with migrated_engine.connect() as conn:
        preserved_val = conn.execute(
            text("SELECT value FROM app_settings WHERE key = 'legacy.flag'")
        ).scalar_one()
    assert preserved_val == "preserved"


@pytest.mark.integration
def test_foreign_keys_relationships_and_history_preservation(db_session) -> None:
    conv = Conversation(title="Audit Preservation")
    tool = Tool(name="system_info", category=ToolCategory.SYSTEM.value)
    workflow = Workflow(name="nightly_cleanup", definition={"nodes": []})
    db_session.add_all([conv, tool, workflow])
    db_session.flush()

    msg = Message(
        conversation_id=conv.id,
        role=MessageRole.USER.value,
        content="Start audit",
    )
    schedule = Schedule(
        workflow_id=workflow.id,
        name="daily_0200",
        trigger_configuration={"hour": 2},
    )
    task = Task(conversation_id=conv.id, title="Run audit")
    db_session.add_all([msg, schedule, task])
    db_session.flush()

    step = TaskStep(task_id=task.id, sequence=1, name="Collect metrics")
    db_session.add(step)
    db_session.flush()

    approval = Approval(
        task_id=task.id,
        task_step_id=step.id,
        action_type="process_stop",
        target="pid:1234",
        parameters_snapshot={"pid": 1234},
    )
    log = ExecutionLog(
        task_id=task.id,
        task_step_id=step.id,
        level=LogLevel.INFO.value,
        event_type="step.queued",
        message="Queued step 1",
    )
    db_session.add_all([approval, log])
    db_session.commit()

    # RESTRICT prevents deleting Task while TaskStep/Approval/ExecutionLog exist
    db_session.delete(task)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # Unique (task_id, sequence) enforced
    db_session.add(TaskStep(task_id=task.id, sequence=1, name="Duplicate sequence"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # Deleting conversation sets task.conversation_id to NULL rather than deleting task history
    db_session.delete(conv)
    db_session.commit()
    db_session.refresh(task)
    assert task.conversation_id is None


@pytest.mark.integration
def test_service_pagination_queries(db_session) -> None:
    conv = conversation_service.create_conversation(
        db_session,
        ConversationCreate(title="Paginated Thread"),
    )
    for idx in range(5):
        conversation_service.add_message(
            db_session,
            conv.id,
            MessageCreate(role=MessageRole.USER, content=f"Msg {idx}"),
        )

    page1, total_msgs = conversation_service.list_messages(db_session, conv.id, limit=2, offset=0)
    page2, _ = conversation_service.list_messages(db_session, conv.id, limit=2, offset=2)
    assert total_msgs == 5
    assert [m.content for m in page1] == ["Msg 0", "Msg 1"]
    assert [m.content for m in page2] == ["Msg 2", "Msg 3"]

    for idx in range(4):
        task_service.create_task(
            db_session,
            TaskCreate(
                title=f"Task {idx}",
                steps=[TaskStepCreate(sequence=1, name="Step 1")],
            ),
        )

    task_page, total_tasks = task_service.list_tasks(db_session, limit=2, offset=1)
    assert total_tasks == 4
    assert len(task_page) == 2
