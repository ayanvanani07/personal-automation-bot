"""Tool registry inspection, configuration, and permission-gated execution endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_app_settings,
    get_db_session,
    get_event_manager,
    get_pagination_params,
    get_tool_registry,
)
from app.core.config import Settings
from app.core.constants import LogLevel, TaskStatus, ToolCategory
from app.core.exceptions import PermissionDeniedError
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.models.task import Task
from app.models.tool import Tool
from app.schemas.approval import ApprovalCreate
from app.schemas.common import PaginatedResponse, PaginationParams
from app.schemas.tool import (
    ToolExecuteRequest,
    ToolExecuteResponse,
    ToolRuntimeResponse,
    ToolUpdate,
)
from app.security.audit_manager import AuditManager
from app.security.permission_manager import PermissionManager
from app.security.policy_engine import PolicyEngine
from app.services import approval_service
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolInterface
from app.tools.registry import ToolRegistry

router = APIRouter()
_audit_manager = AuditManager()


def _to_runtime_response(record: Tool, tool: ToolInterface) -> ToolRuntimeResponse:
    defn = tool.definition
    return ToolRuntimeResponse(
        id=record.id,
        name=record.name,
        description=record.description,
        category=ToolCategory(record.category),
        enabled=record.enabled,
        configuration=record.configuration,
        created_at=record.created_at,
        updated_at=record.updated_at,
        default_risk=defn.default_risk,
        requires_approval_by_default=defn.requires_approval_by_default,
        enabled_by_default=defn.enabled_by_default,
        timeout_seconds=defn.timeout_seconds,
        supported_platforms=list(defn.supported_platforms),
        parameters_schema=defn.parameters_schema,
        output_schema=defn.output_schema,
    )


@router.get("", response_model=PaginatedResponse[ToolRuntimeResponse], summary="List tools")
def list_tools(
    db: Annotated[Session, Depends(get_db_session)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
) -> PaginatedResponse[ToolRuntimeResponse]:
    """List registered tools with persisted status and risk classification metadata."""
    records = registry.sync_to_database(db)
    by_name = {record.name: record for record in records}

    merged = [
        _to_runtime_response(by_name[tool.definition.name], tool)
        for tool in registry.list_tools()
        if tool.definition.name in by_name
    ]
    total = len(merged)
    sliced = merged[pagination.offset : pagination.offset + pagination.limit]
    return PaginatedResponse[ToolRuntimeResponse](
        items=sliced,
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get("/{tool_name}", response_model=ToolRuntimeResponse, summary="Get tool details")
def get_tool(
    tool_name: str,
    db: Annotated[Session, Depends(get_db_session)],
    registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
) -> ToolRuntimeResponse:
    """Retrieve a registered tool and its runtime schema."""
    tool = registry.get(tool_name)
    record = registry.get_record(db, tool_name)
    return _to_runtime_response(record, tool)


@router.patch("/{tool_name}", response_model=ToolRuntimeResponse, summary="Update tool settings")
def update_tool(
    tool_name: str,
    payload: ToolUpdate,
    db: Annotated[Session, Depends(get_db_session)],
    registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> ToolRuntimeResponse:
    """Enable, disable, or update persisted configuration for a registered tool."""
    tool = registry.get(tool_name)
    updated = registry.update_record(db, tool_name, payload)
    _audit_manager.record(
        db,
        level=LogLevel.INFO,
        event_type="tool.updated",
        message=f"Updated tool '{tool_name}' (enabled={updated.enabled}).",
        metadata={"tool_name": tool_name, "enabled": updated.enabled},
    )
    event_manager.publish_sync(
        EventType.TOOL_UPDATED,
        {"tool_name": tool_name, "enabled": updated.enabled},
    )
    return _to_runtime_response(updated, tool)


@router.post("/{tool_name}/execute", response_model=ToolExecuteResponse, summary="Execute tool")
def execute_tool(
    tool_name: str,
    payload: ToolExecuteRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    registry: Annotated[ToolRegistry, Depends(get_tool_registry)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> ToolExecuteResponse:
    """Execute a registered tool after centralized risk, policy, and approval enforcement."""
    tool = registry.get(tool_name)
    record = registry.get_record(db, tool_name)
    validated_params = tool.validate_parameters(payload.parameters)

    allowed_roots = settings.resolved_allowed_filesystem_roots
    context = ToolContext(
        allowed_roots=allowed_roots,
        task_id=payload.task_id,
        approval_id=payload.approval_id,
        dry_run=payload.dry_run,
    )
    target = tool.resolve_target(validated_params, context)

    permission_manager = PermissionManager(
        policy_engine=PolicyEngine(
            require_approval_for_high_risk=settings.require_approval_for_high_risk,
            allowed_local_hosts=settings.browser_allowed_local_hosts,
            allow_visible_browser_mode=settings.browser_allow_visible_mode,
        )
    )
    check = permission_manager.authorize_tool_execution(
        db=db,
        tool_name=tool_name,
        tool_enabled=record.enabled,
        category=tool.definition.category,
        default_risk=tool.definition.default_risk,
        parameters=validated_params,
        target=target,
        allowed_roots=allowed_roots,
        approval_id=payload.approval_id,
        dry_run=payload.dry_run,
    )

    if not check.allowed and not check.requires_approval:
        _audit_manager.record(
            db,
            task_id=payload.task_id,
            level=LogLevel.WARNING,
            event_type="tool.denied",
            message=f"Denied execution of '{tool_name}': {check.evaluation.reason}",
            metadata={
                "tool_name": tool_name,
                "target": target,
                "risk_level": check.evaluation.risk.level.value,
                "parameters": validated_params,
            },
        )
        raise PermissionDeniedError(
            check.evaluation.reason,
            details={
                "tool": tool_name,
                "risk_level": check.evaluation.risk.level.value,
            },
        )

    if check.requires_approval:
        task_id = payload.task_id
        if task_id is None:
            ad_hoc_task = Task(
                title=f"Tool approval: {tool_name}",
                description=check.evaluation.reason,
                status=TaskStatus.AWAITING_APPROVAL.value,
                priority=3,
            )
            db.add(ad_hoc_task)
            db.commit()
            db.refresh(ad_hoc_task)
            task_id = ad_hoc_task.id

        approval = approval_service.create_approval_request(
            db,
            ApprovalCreate(
                task_id=task_id,
                action_type=tool_name,
                target=target,
                parameters_snapshot=validated_params,
            ),
            event_manager=event_manager,
        )
        return ToolExecuteResponse(
            status="awaiting_approval",
            tool_name=tool_name,
            risk_level=check.evaluation.risk.level,
            policy_decision=check.evaluation.decision,
            approval_id=approval.id,
            message=check.evaluation.reason,
            result=None,
        )

    if check.authorization is None:
        raise PermissionDeniedError("Tool execution could not be authorized.")

    result = registry.execute_authorized(tool, check.authorization, context)
    _audit_manager.record(
        db,
        task_id=payload.task_id,
        level=LogLevel.INFO if result.success else LogLevel.ERROR,
        event_type="tool.executed",
        message=result.message or f"Executed '{tool_name}'.",
        metadata={
            "tool_name": tool_name,
            "target": target,
            "risk_level": check.evaluation.risk.level.value,
            "approval_id": str(payload.approval_id) if payload.approval_id else None,
            "approval_consumed": check.verified_approval is not None and not payload.dry_run,
            "dry_run": payload.dry_run,
            "duration_ms": result.duration_ms,
            "parameters": validated_params,
        },
    )
    event_manager.publish_sync(
        EventType.TOOL_EXECUTED,
        {
            "tool_name": tool_name,
            "target": target,
            "success": result.success,
            "risk_level": check.evaluation.risk.level.value,
        },
    )
    action = str(validated_params.get("action", "")).lower()
    if tool_name == "windows_apps" and action == "launch" and result.success:
        event_manager.publish_sync(
            EventType.WINDOWS_APPLICATION_LAUNCHED,
            {"target": target, "app_id": result.data.get("app_id") if isinstance(result.data, dict) else target},
        )
    elif tool_name == "windows_windows" and action == "close" and result.success:
        event_manager.publish_sync(EventType.WINDOWS_WINDOW_CLOSED, {"target": target})
    elif tool_name == "windows_windows" and action in {"focus", "minimize", "maximize", "restore"} and result.success:
        event_manager.publish_sync(EventType.WINDOWS_WINDOW_STATE_CHANGED, {"target": target, "action": action})
    elif tool_name == "filesystem_inspector" and action == "organize_plan" and result.success:
        event_manager.publish_sync(EventType.FILESYSTEM_ORGANIZATION_PROPOSED, {"target": target})
    elif tool_name == "filesystem_organizer" and result.success:
        event_manager.publish_sync(EventType.FILESYSTEM_ORGANIZATION_COMPLETED, {"target": target})
    elif tool_name == "process_manager" and action == "terminate" and result.success:
        event_manager.publish_sync(EventType.PROCESS_TERMINATION_COMPLETED, {"target": target})
    return ToolExecuteResponse(
        status="executed",
        tool_name=tool_name,
        risk_level=check.evaluation.risk.level,
        policy_decision=check.evaluation.decision,
        approval_id=payload.approval_id,
        message=result.message,
        result=result.model_dump(mode="json"),
    )
