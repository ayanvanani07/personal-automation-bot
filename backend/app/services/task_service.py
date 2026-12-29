"""Service layer for task persistence and validated status transitions."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.constants import ALLOWED_TASK_TRANSITIONS, TaskStatus, TaskStepStatus
from app.core.exceptions import InvalidStateTransitionError, NotFoundError
from app.models.conversation import Conversation
from app.models.task import Task
from app.models.task_step import TaskStep
from app.schemas.task import TaskCreate, TaskUpdate
from app.utils.datetime_utils import utc_now


def create_task(db: Session, payload: TaskCreate) -> Task:
    """Create a task and optional ordered steps within a single transaction."""
    if payload.conversation_id is not None:
        conversation = db.get(Conversation, payload.conversation_id)
        if conversation is None:
            raise NotFoundError("Conversation", payload.conversation_id)

    task = Task(
        conversation_id=payload.conversation_id,
        title=payload.title,
        description=payload.description,
        status=TaskStatus.PENDING.value,
        priority=payload.priority,
    )
    for step_payload in sorted(payload.steps, key=lambda step: step.sequence):
        task.steps.append(
            TaskStep(
                sequence=step_payload.sequence,
                name=step_payload.name,
                description=step_payload.description,
                status=TaskStepStatus.PENDING.value,
                input_data=step_payload.input_data,
            )
        )

    db.add(task)
    db.commit()
    return get_task_with_steps(db, task.id)


def get_task(db: Session, task_id: UUID) -> Task:
    """Retrieve a task by ID or raise NotFoundError."""
    task = db.get(Task, task_id)
    if task is None:
        raise NotFoundError("Task", task_id)
    return task


def get_task_with_steps(db: Session, task_id: UUID) -> Task:
    """Retrieve a task along with its ordered steps."""
    stmt = select(Task).options(selectinload(Task.steps)).where(Task.id == task_id)
    task = db.scalar(stmt)
    if task is None:
        raise NotFoundError("Task", task_id)
    return task


def list_tasks(
    db: Session,
    *,
    status: TaskStatus | None = None,
    conversation_id: UUID | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Task], int]:
    """List tasks with optional status and conversation filters."""
    count_stmt = select(func.count()).select_from(Task)
    items_stmt = select(Task)

    if status is not None:
        count_stmt = count_stmt.where(Task.status == status.value)
        items_stmt = items_stmt.where(Task.status == status.value)
    if conversation_id is not None:
        count_stmt = count_stmt.where(Task.conversation_id == conversation_id)
        items_stmt = items_stmt.where(Task.conversation_id == conversation_id)

    total = db.scalar(count_stmt) or 0
    items = list(
        db.scalars(
            items_stmt.order_by(Task.created_at.desc(), Task.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return items, int(total)


def update_task(db: Session, task_id: UUID, payload: TaskUpdate) -> Task:
    """Update task metadata and validate status transitions when status changes."""
    task = get_task(db, task_id)
    fields = payload.model_fields_set
    now = utc_now()

    if "status" in fields and payload.status is not None:
        current_status = TaskStatus(task.status)
        target_status = payload.status
        if target_status != current_status:
            allowed_targets = ALLOWED_TASK_TRANSITIONS.get(current_status, frozenset())
            if target_status not in allowed_targets:
                raise InvalidStateTransitionError(current_status.value, target_status.value)
            task.status = target_status.value
            if target_status == TaskStatus.RUNNING and task.started_at is None:
                task.started_at = now
            if (
                target_status in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}
                and task.completed_at is None
            ):
                task.completed_at = now

    if "title" in fields and payload.title is not None:
        task.title = payload.title
    if "description" in fields:
        task.description = payload.description
    if "priority" in fields and payload.priority is not None:
        task.priority = payload.priority
    if "error_message" in fields:
        task.error_message = payload.error_message

    task.updated_at = now
    db.commit()
    return get_task_with_steps(db, task.id)
