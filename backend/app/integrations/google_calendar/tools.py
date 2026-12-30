"""Google Calendar IntegrationAdapter and 7 registered ToolInterface implementations."""

import time
from datetime import datetime
from typing import Any
from uuid import UUID

from app.core.constants import (
    IntegrationConnectionStatus,
    IntegrationProvider,
    RiskLevel,
    ToolCategory,
)
from app.core.exceptions import DomainValidationError
from app.database.session import session_scope
from app.integrations.base.integration_interface import IntegrationAdapter
from app.integrations.exceptions import IntegrationError
from app.integrations.google_calendar.client import GoogleCalendarClient
from app.integrations.google_calendar.service import GoogleCalendarService
from app.integrations.integration_config import PROVIDER_SPECS
from app.integrations.integration_manager import IntegrationManager
from app.integrations.schemas import (
    CalendarCreateEventRequest,
    CalendarUpdateEventRequest,
    IntegrationHealthResponse,
)
from app.models.integration import IntegrationConnection
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.utils.datetime_utils import utc_now


def _opt_uuid(raw: Any) -> UUID | None:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    try:
        return raw if isinstance(raw, UUID) else UUID(str(raw).strip())
    except ValueError as exc:
        raise DomainValidationError("'connection_id' must be a valid UUID.") from exc


def _parse_iso_dt(raw: Any, field: str, *, required: bool = False) -> datetime | None:
    if raw is None:
        if required:
            raise DomainValidationError(f"'{field}' ISO-8601 datetime is required.")
        return None
    if isinstance(raw, datetime):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return datetime.fromisoformat(raw.strip())
        except ValueError as exc:
            raise DomainValidationError(f"'{field}' must be a valid ISO-8601 datetime.") from exc
    raise DomainValidationError(f"Invalid datetime value for '{field}'.")


def _req_str(raw: Any, field: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise DomainValidationError(f"'{field}' must be a non-empty string.")
    return raw.strip()


class _CalendarToolBase(ToolInterface):
    def __init__(self, service: GoogleCalendarService) -> None:
        self._service = service

    @staticmethod
    def _elapsed_ms(started: float) -> float:
        return round((time.perf_counter() - started) * 1000.0, 2)

    @staticmethod
    def _error_result(tool_name: str, started: float, exc: IntegrationError) -> ToolResult:
        return ToolResult(
            success=False,
            tool_name=tool_name,
            message=exc.message,
            error=exc.error_code,
            duration_ms=_CalendarToolBase._elapsed_ms(started),
        )


class CalendarListCalendarsTool(_CalendarToolBase):
    definition = ToolDefinition(
        name="calendar_list_calendars",
        description="List accessible Google Calendars and their configured IANA timezones.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "properties": {"connection_id": {"type": "string"}},
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {"connection_id": str(cid) if cid else None}

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"google_calendar:{parameters.get('connection_id') or 'default'}:calendars"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.list_calendars(
                    db, connection_id=_opt_uuid(parameters.get("connection_id"))
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Listed {len(data['calendars'])} calendar(s).",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class CalendarListEventsTool(_CalendarToolBase):
    definition = ToolDefinition(
        name="calendar_list_events",
        description="List or search upcoming Google Calendar events within an optional date window.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "properties": {
                "connection_id": {"type": "string"},
                "calendar_id": {"type": "string", "default": "primary"},
                "time_min": {"type": "string"},
                "time_max": {"type": "string"},
                "query": {"type": "string"},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        t_min = _parse_iso_dt(parameters.get("time_min"), "time_min")
        t_max = _parse_iso_dt(parameters.get("time_max"), "time_max")
        return {
            "connection_id": str(cid) if cid else None,
            "calendar_id": str(parameters.get("calendar_id") or "primary").strip() or "primary",
            "time_min": t_min.isoformat() if t_min else None,
            "time_max": t_max.isoformat() if t_max else None,
            "query": str(parameters["query"]).strip() if parameters.get("query") else None,
            "max_results": max(1, min(50, int(parameters.get("max_results", 20)))),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"google_calendar:{parameters.get('calendar_id', 'primary')}:events"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.list_events(
                    db,
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                    calendar_id=parameters.get("calendar_id", "primary"),
                    time_min=_parse_iso_dt(parameters.get("time_min"), "time_min"),
                    time_max=_parse_iso_dt(parameters.get("time_max"), "time_max"),
                    query=parameters.get("query"),
                    max_results=int(parameters.get("max_results", 20)),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Listed {data['total']} calendar event(s).",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class CalendarGetEventTool(_CalendarToolBase):
    definition = ToolDefinition(
        name="calendar_get_event",
        description="Get sanitized event details for one Google Calendar event.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["event_id"],
            "properties": {
                "connection_id": {"type": "string"},
                "calendar_id": {"type": "string", "default": "primary"},
                "event_id": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "calendar_id": str(parameters.get("calendar_id") or "primary").strip() or "primary",
            "event_id": _req_str(parameters.get("event_id"), "event_id"),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"google_calendar:event:{parameters.get('event_id', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.get_event(
                    db,
                    parameters["event_id"],
                    calendar_id=parameters.get("calendar_id", "primary"),
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Retrieved Google Calendar event.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class CalendarFindFreeTimeTool(_CalendarToolBase):
    definition = ToolDefinition(
        name="calendar_find_free_time",
        description="Find available free slots within a date/time window respecting timezones.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["time_min", "time_max"],
            "properties": {
                "connection_id": {"type": "string"},
                "calendar_id": {"type": "string", "default": "primary"},
                "time_min": {"type": "string"},
                "time_max": {"type": "string"},
                "duration_minutes": {"type": "integer", "minimum": 5, "maximum": 1440, "default": 30},
                "timezone": {"type": "string", "default": "UTC"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        t_min = _parse_iso_dt(parameters.get("time_min"), "time_min", required=True)
        t_max = _parse_iso_dt(parameters.get("time_max"), "time_max", required=True)
        assert t_min is not None and t_max is not None
        if t_max <= t_min:
            raise DomainValidationError("'time_max' must be strictly later than 'time_min'.")
        return {
            "connection_id": str(cid) if cid else None,
            "calendar_id": str(parameters.get("calendar_id") or "primary").strip() or "primary",
            "time_min": t_min.isoformat(),
            "time_max": t_max.isoformat(),
            "duration_minutes": max(5, min(1440, int(parameters.get("duration_minutes", 30)))),
            "timezone": str(parameters.get("timezone") or "UTC").strip(),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"google_calendar:{parameters.get('calendar_id', 'primary')}:free_time"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            t_min = _parse_iso_dt(parameters.get("time_min"), "time_min", required=True)
            t_max = _parse_iso_dt(parameters.get("time_max"), "time_max", required=True)
            assert t_min is not None and t_max is not None
            with session_scope() as db:
                data = self._service.find_free_time(
                    db,
                    time_min=t_min,
                    time_max=t_max,
                    duration_minutes=int(parameters.get("duration_minutes", 30)),
                    calendar_id=parameters.get("calendar_id", "primary"),
                    timezone_name=parameters.get("timezone", "UTC"),
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Found {len(data['free_slots'])} open slot(s).",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class CalendarCreateEventTool(_CalendarToolBase):
    definition = ToolDefinition(
        name="calendar_create_event",
        description="Create a Google Calendar event (HIGH-risk operation requiring explicit approval).",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=True,
        parameters_schema={
            "type": "object",
            "required": ["summary", "start_time", "end_time"],
            "properties": {
                "connection_id": {"type": "string"},
                "calendar_id": {"type": "string", "default": "primary"},
                "summary": {"type": "string"},
                "description": {"type": "string"},
                "location": {"type": "string"},
                "start_time": {"type": "string"},
                "end_time": {"type": "string"},
                "timezone": {"type": "string", "default": "UTC"},
                "attendees": {"type": "array", "items": {"type": "string"}},
                "recurrence": {"type": "array", "items": {"type": "string"}},
                "reminder_minutes": {"type": "integer", "minimum": 0, "maximum": 40320},
                "check_conflicts": {"type": "boolean", "default": True},
                "idempotency_key": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        req = CalendarCreateEventRequest(
            connection_id=cid,
            calendar_id=str(parameters.get("calendar_id") or "primary").strip() or "primary",
            summary=_req_str(parameters.get("summary"), "summary"),
            description=parameters.get("description"),
            location=parameters.get("location"),
            start_time=_parse_iso_dt(parameters.get("start_time"), "start_time", required=True),  # type: ignore[arg-type]
            end_time=_parse_iso_dt(parameters.get("end_time"), "end_time", required=True),  # type: ignore[arg-type]
            timezone=str(parameters.get("timezone") or "UTC").strip(),
            attendees=list(parameters.get("attendees") or []),
            recurrence=list(parameters.get("recurrence") or []),
            reminder_minutes=parameters.get("reminder_minutes"),
            check_conflicts=bool(parameters.get("check_conflicts", True)),
            idempotency_key=parameters.get("idempotency_key"),
        )
        return req.model_dump(mode="json", exclude={"approval_id"})

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"google_calendar:create:{parameters.get('summary', '')}"

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            req = CalendarCreateEventRequest.model_validate(parameters)
            if not req.idempotency_key and context.task_step_id is not None:
                req.idempotency_key = f"step:{context.task_step_id}"
            with session_scope() as db:
                data = self._service.create_event(db, req)
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Created Google Calendar event.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class CalendarUpdateEventTool(_CalendarToolBase):
    definition = ToolDefinition(
        name="calendar_update_event",
        description="Modify a Google Calendar event (HIGH-risk operation requiring explicit approval).",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=True,
        parameters_schema={
            "type": "object",
            "required": ["event_id"],
            "properties": {
                "connection_id": {"type": "string"},
                "calendar_id": {"type": "string", "default": "primary"},
                "event_id": {"type": "string"},
                "summary": {"type": "string"},
                "description": {"type": "string"},
                "location": {"type": "string"},
                "start_time": {"type": "string"},
                "end_time": {"type": "string"},
                "timezone": {"type": "string"},
                "attendees": {"type": "array", "items": {"type": "string"}},
                "recurrence": {"type": "array", "items": {"type": "string"}},
                "status": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        eid = _req_str(parameters.get("event_id"), "event_id")
        req = CalendarUpdateEventRequest(
            connection_id=cid,
            calendar_id=str(parameters.get("calendar_id") or "primary").strip() or "primary",
            summary=parameters.get("summary"),
            description=parameters.get("description"),
            location=parameters.get("location"),
            start_time=_parse_iso_dt(parameters.get("start_time"), "start_time"),
            end_time=_parse_iso_dt(parameters.get("end_time"), "end_time"),
            timezone=parameters.get("timezone"),
            attendees=parameters.get("attendees"),
            recurrence=parameters.get("recurrence"),
            status=parameters.get("status"),
        )
        dumped = req.model_dump(mode="json", exclude={"approval_id"})
        dumped["event_id"] = eid
        return dumped

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"google_calendar:update:{parameters.get('event_id', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            eid = _req_str(parameters.get("event_id"), "event_id")
            req_data = {k: v for k, v in parameters.items() if k != "event_id"}
            req = CalendarUpdateEventRequest.model_validate(req_data)
            with session_scope() as db:
                data = self._service.update_event(db, eid, req)
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Updated Google Calendar event.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class CalendarDeleteEventTool(_CalendarToolBase):
    definition = ToolDefinition(
        name="calendar_delete_event",
        description="Delete/cancel a Google Calendar event (HIGH-risk operation requiring explicit approval).",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=True,
        parameters_schema={
            "type": "object",
            "required": ["event_id"],
            "properties": {
                "connection_id": {"type": "string"},
                "calendar_id": {"type": "string", "default": "primary"},
                "event_id": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "calendar_id": str(parameters.get("calendar_id") or "primary").strip() or "primary",
            "event_id": _req_str(parameters.get("event_id"), "event_id"),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"google_calendar:delete:{parameters.get('event_id', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.delete_event(
                    db,
                    parameters["event_id"],
                    calendar_id=parameters.get("calendar_id", "primary"),
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Deleted Google Calendar event.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GoogleCalendarIntegrationAdapter(IntegrationAdapter):
    """Official Google Calendar v3 integration adapter."""

    provider = IntegrationProvider.GOOGLE_CALENDAR
    display_name = PROVIDER_SPECS[IntegrationProvider.GOOGLE_CALENDAR].display_name
    description = PROVIDER_SPECS[IntegrationProvider.GOOGLE_CALENDAR].description
    default_scopes = PROVIDER_SPECS[IntegrationProvider.GOOGLE_CALENDAR].default_scopes
    allowed_scopes = PROVIDER_SPECS[IntegrationProvider.GOOGLE_CALENDAR].allowed_scopes

    def __init__(self, manager: IntegrationManager) -> None:
        self._manager = manager
        self._client = GoogleCalendarClient(manager)

    def check_health(
        self,
        connection: IntegrationConnection,
        access_token: str,
    ) -> IntegrationHealthResponse:
        with session_scope() as db:
            cal = self._client.get_calendar(db, connection, access_token, "primary")
        summary = str(cal.get("summary") or connection.account_identifier)
        return IntegrationHealthResponse(
            provider=self.provider,
            connection_id=connection.id,
            healthy=True,
            status=IntegrationConnectionStatus.CONNECTED,
            checked_at=utc_now(),
            message=f"Google Calendar API healthy for {summary}.",
        )

    def build_tools(self, manager: IntegrationManager) -> list[ToolInterface]:
        svc = GoogleCalendarService(manager)
        return [
            CalendarListCalendarsTool(svc),
            CalendarListEventsTool(svc),
            CalendarGetEventTool(svc),
            CalendarFindFreeTimeTool(svc),
            CalendarCreateEventTool(svc),
            CalendarUpdateEventTool(svc),
            CalendarDeleteEventTool(svc),
        ]
