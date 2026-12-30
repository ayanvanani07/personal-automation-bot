"""Gmail IntegrationAdapter and 11 registered ToolInterface implementations."""

import time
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
from app.integrations.gmail.client import GmailClient
from app.integrations.gmail.service import GmailService
from app.integrations.integration_config import PROVIDER_SPECS
from app.integrations.integration_manager import IntegrationManager
from app.integrations.schemas import (
    GmailCreateDraftRequest,
    GmailSendMessageRequest,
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


def _req_str(raw: Any, field: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise DomainValidationError(f"'{field}' must be a non-empty string.")
    return raw.strip()


def _str_list(raw: Any, field: str, *, required: bool = False) -> list[str]:
    if raw is None:
        if required:
            raise DomainValidationError(f"'{field}' list is required.")
        return []
    if not isinstance(raw, list) or not all(isinstance(item, str) and item.strip() for item in raw):
        raise DomainValidationError(f"'{field}' must be an array of non-empty strings.")
    cleaned = [item.strip() for item in raw]
    if required and not cleaned:
        raise DomainValidationError(f"'{field}' cannot be empty.")
    return cleaned


class _GmailToolBase(ToolInterface):
    def __init__(self, service: GmailService) -> None:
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
            duration_ms=_GmailToolBase._elapsed_ms(started),
        )


class GmailListMessagesTool(_GmailToolBase):
    definition = ToolDefinition(
        name="gmail_list_messages",
        description="List recent Gmail messages with optional label or unread filters.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "properties": {
                "connection_id": {"type": "string"},
                "label_ids": {"type": "array", "items": {"type": "string"}},
                "unread_only": {"type": "boolean", "default": False},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 50, "default": 15},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        max_r = int(parameters.get("max_results", 15))
        if max_r < 1 or max_r > 50:
            raise DomainValidationError("'max_results' must be between 1 and 50.")
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "label_ids": _str_list(parameters.get("label_ids"), "label_ids"),
            "unread_only": bool(parameters.get("unread_only", False)),
            "max_results": max_r,
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"gmail:{parameters.get('connection_id') or 'default'}:messages"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.list_messages(
                    db,
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                    label_ids=parameters.get("label_ids") or None,
                    unread_only=bool(parameters.get("unread_only", False)),
                    max_results=int(parameters.get("max_results", 15)),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Listed {data['total']} Gmail message(s).",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GmailSearchMessagesTool(_GmailToolBase):
    definition = ToolDefinition(
        name="gmail_search_messages",
        description="Search Gmail messages using official Gmail search query syntax.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["query"],
            "properties": {
                "connection_id": {"type": "string"},
                "query": {"type": "string"},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 50, "default": 15},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "query": _req_str(parameters.get("query"), "query"),
            "max_results": max(1, min(50, int(parameters.get("max_results", 15)))),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"gmail:search:{parameters.get('query', '')[:80]}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.list_messages(
                    db,
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                    query=parameters["query"],
                    max_results=int(parameters.get("max_results", 15)),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Found {data['total']} Gmail message(s) matching query.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GmailGetMessageTool(_GmailToolBase):
    definition = ToolDefinition(
        name="gmail_get_message",
        description="Read sanitized message content, headers, and attachment metadata for one Gmail message.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["message_id"],
            "properties": {
                "connection_id": {"type": "string"},
                "message_id": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "message_id": _req_str(parameters.get("message_id"), "message_id"),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"gmail:message:{parameters.get('message_id', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.get_message(
                    db,
                    parameters["message_id"],
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Retrieved sanitized Gmail message details.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GmailGetThreadTool(_GmailToolBase):
    definition = ToolDefinition(
        name="gmail_get_thread",
        description="Retrieve an ordered Gmail message thread with neutralized external text.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["thread_id"],
            "properties": {
                "connection_id": {"type": "string"},
                "thread_id": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "thread_id": _req_str(parameters.get("thread_id"), "thread_id"),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"gmail:thread:{parameters.get('thread_id', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.get_thread(
                    db,
                    parameters["thread_id"],
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Retrieved Gmail thread with {len(data['messages'])} message(s).",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GmailListLabelsTool(_GmailToolBase):
    definition = ToolDefinition(
        name="gmail_list_labels",
        description="List Gmail system and user labels.",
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
        return f"gmail:{parameters.get('connection_id') or 'default'}:labels"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.list_labels(
                    db, connection_id=_opt_uuid(parameters.get("connection_id"))
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Retrieved {len(data['labels'])} Gmail label(s).",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GmailCreateDraftTool(_GmailToolBase):
    definition = ToolDefinition(
        name="gmail_create_draft",
        description="Create an unsent Gmail email draft (does not send messages).",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["to", "subject", "body_text"],
            "properties": {
                "connection_id": {"type": "string"},
                "to": {"type": "array", "items": {"type": "string"}},
                "cc": {"type": "array", "items": {"type": "string"}},
                "bcc": {"type": "array", "items": {"type": "string"}},
                "subject": {"type": "string"},
                "body_text": {"type": "string"},
                "body_html": {"type": "string"},
                "thread_id": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        req = GmailCreateDraftRequest(
            connection_id=cid,
            to=_str_list(parameters.get("to"), "to", required=True),
            cc=_str_list(parameters.get("cc"), "cc"),
            bcc=_str_list(parameters.get("bcc"), "bcc"),
            subject=_req_str(parameters.get("subject"), "subject"),
            body_text=_req_str(parameters.get("body_text"), "body_text"),
            body_html=parameters.get("body_html"),
            thread_id=parameters.get("thread_id"),
        )
        return req.model_dump(mode="json")

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        recipients = ",".join(parameters.get("to") or [])
        return f"gmail:draft:{recipients}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            req = GmailCreateDraftRequest.model_validate(parameters)
            with session_scope() as db:
                data = self._service.create_draft(db, req)
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Created Gmail draft without sending.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GmailMarkReadTool(_GmailToolBase):
    definition = ToolDefinition(
        name="gmail_mark_read",
        description="Mark a Gmail message as read or unread.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["message_id"],
            "properties": {
                "connection_id": {"type": "string"},
                "message_id": {"type": "string"},
                "read": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "message_id": _req_str(parameters.get("message_id"), "message_id"),
            "read": bool(parameters.get("read", True)),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"gmail:message:{parameters.get('message_id', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.mark_read(
                    db,
                    parameters["message_id"],
                    read=bool(parameters.get("read", True)),
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Updated Gmail read state.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GmailArchiveMessageTool(_GmailToolBase):
    definition = ToolDefinition(
        name="gmail_archive_message",
        description="Archive a Gmail message (removes INBOX label) and optionally update STARRED.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["message_id"],
            "properties": {
                "connection_id": {"type": "string"},
                "message_id": {"type": "string"},
                "star": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        star = parameters.get("star")
        return {
            "connection_id": str(cid) if cid else None,
            "message_id": _req_str(parameters.get("message_id"), "message_id"),
            "star": bool(star) if star is not None else None,
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"gmail:archive:{parameters.get('message_id', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.archive_message(
                    db,
                    parameters["message_id"],
                    star=parameters.get("star"),
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Archived Gmail message.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GmailAddLabelTool(_GmailToolBase):
    definition = ToolDefinition(
        name="gmail_add_label",
        description="Add or remove Gmail labels on a specific message.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["message_id"],
            "properties": {
                "connection_id": {"type": "string"},
                "message_id": {"type": "string"},
                "add_labels": {"type": "array", "items": {"type": "string"}},
                "remove_labels": {"type": "array", "items": {"type": "string"}},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        add_l = _str_list(parameters.get("add_labels"), "add_labels")
        rem_l = _str_list(parameters.get("remove_labels"), "remove_labels")
        if not add_l and not rem_l:
            raise DomainValidationError("Provide at least one label in 'add_labels' or 'remove_labels'.")
        return {
            "connection_id": str(cid) if cid else None,
            "message_id": _req_str(parameters.get("message_id"), "message_id"),
            "add_labels": add_l,
            "remove_labels": rem_l,
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"gmail:label:{parameters.get('message_id', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.modify_labels(
                    db,
                    parameters["message_id"],
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                    add_labels=parameters.get("add_labels") or None,
                    remove_labels=parameters.get("remove_labels") or None,
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Updated labels on Gmail message.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GmailSendMessageTool(_GmailToolBase):
    definition = ToolDefinition(
        name="gmail_send_message",
        description="Send an email or reply via Gmail (HIGH-risk operation requiring explicit approval).",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=True,
        parameters_schema={
            "type": "object",
            "required": ["to", "subject", "body_text"],
            "properties": {
                "connection_id": {"type": "string"},
                "to": {"type": "array", "items": {"type": "string"}},
                "cc": {"type": "array", "items": {"type": "string"}},
                "bcc": {"type": "array", "items": {"type": "string"}},
                "subject": {"type": "string"},
                "body_text": {"type": "string"},
                "body_html": {"type": "string"},
                "thread_id": {"type": "string"},
                "in_reply_to": {"type": "string"},
                "idempotency_key": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        req = GmailSendMessageRequest(
            connection_id=cid,
            to=_str_list(parameters.get("to"), "to", required=True),
            cc=_str_list(parameters.get("cc"), "cc"),
            bcc=_str_list(parameters.get("bcc"), "bcc"),
            subject=_req_str(parameters.get("subject"), "subject"),
            body_text=_req_str(parameters.get("body_text"), "body_text"),
            body_html=parameters.get("body_html"),
            thread_id=parameters.get("thread_id"),
            in_reply_to=parameters.get("in_reply_to"),
            idempotency_key=parameters.get("idempotency_key"),
        )
        return req.model_dump(mode="json", exclude={"approval_id"})

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        recipients = ",".join(parameters.get("to") or [])
        return f"gmail:send:{recipients}"

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            req = GmailSendMessageRequest.model_validate(parameters)
            if not req.idempotency_key and context.task_step_id is not None:
                req.idempotency_key = f"step:{context.task_step_id}"
            with session_scope() as db:
                data = self._service.send_message(db, req)
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Sent email via Gmail.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GmailTrashMessageTool(_GmailToolBase):
    definition = ToolDefinition(
        name="gmail_trash_message",
        description="Move a Gmail message to Trash (HIGH-risk operation requiring explicit approval).",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=True,
        parameters_schema={
            "type": "object",
            "required": ["message_id"],
            "properties": {
                "connection_id": {"type": "string"},
                "message_id": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "message_id": _req_str(parameters.get("message_id"), "message_id"),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"gmail:trash:{parameters.get('message_id', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.trash_message(
                    db,
                    parameters["message_id"],
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Moved Gmail message to Trash.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GmailIntegrationAdapter(IntegrationAdapter):
    """Official Gmail REST integration adapter."""

    provider = IntegrationProvider.GMAIL
    display_name = PROVIDER_SPECS[IntegrationProvider.GMAIL].display_name
    description = PROVIDER_SPECS[IntegrationProvider.GMAIL].description
    default_scopes = PROVIDER_SPECS[IntegrationProvider.GMAIL].default_scopes
    allowed_scopes = PROVIDER_SPECS[IntegrationProvider.GMAIL].allowed_scopes

    def __init__(self, manager: IntegrationManager) -> None:
        self._manager = manager
        self._client = GmailClient(manager)

    def check_health(
        self,
        connection: IntegrationConnection,
        access_token: str,
    ) -> IntegrationHealthResponse:
        with session_scope() as db:
            profile = self._client.get_profile(db, connection, access_token)
        email = str(profile.get("emailAddress") or connection.account_identifier)
        return IntegrationHealthResponse(
            provider=self.provider,
            connection_id=connection.id,
            healthy=True,
            status=IntegrationConnectionStatus.CONNECTED,
            checked_at=utc_now(),
            message=f"Gmail API healthy for {email}.",
        )

    def build_tools(self, manager: IntegrationManager) -> list[ToolInterface]:
        svc = GmailService(manager)
        return [
            GmailListMessagesTool(svc),
            GmailSearchMessagesTool(svc),
            GmailGetMessageTool(svc),
            GmailGetThreadTool(svc),
            GmailListLabelsTool(svc),
            GmailCreateDraftTool(svc),
            GmailMarkReadTool(svc),
            GmailArchiveMessageTool(svc),
            GmailAddLabelTool(svc),
            GmailSendMessageTool(svc),
            GmailTrashMessageTool(svc),
        ]
