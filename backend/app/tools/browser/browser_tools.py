"""All 25 registered Phase 8 Playwright browser tools backed by BrowserManager."""

import time
from typing import Any
from uuid import UUID

from app.core.constants import RiskLevel, ToolCategory
from app.core.exceptions import DomainValidationError
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.browser.browser_manager import BrowserManager
from app.tools.browser.interaction import ALLOWED_BROWSER_KEYS
from app.tools.browser.schemas import BrowserLocatorSpec

_LOCATOR_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["strategy", "value"],
    "properties": {
        "strategy": {
            "type": "string",
            "enum": ["role", "label", "placeholder", "text", "testid", "css"],
        },
        "value": {"type": "string"},
        "name": {"type": "string"},
        "exact": {"type": "boolean", "default": False},
    },
}


def _parse_uuid(raw: Any, field: str = "session_id") -> UUID:
    if not isinstance(raw, (str, UUID)) or not str(raw).strip():
        raise DomainValidationError(f"'{field}' must be a valid UUID string.")
    try:
        return raw if isinstance(raw, UUID) else UUID(str(raw).strip())
    except ValueError as exc:
        raise DomainValidationError(f"'{field}' is not a valid UUID.") from exc


def _parse_optional_page_id(raw: Any) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise DomainValidationError("'page_id' must be a string when supplied.")
    stripped = raw.strip()
    return stripped or None


def _parse_locator(raw: Any, *, required: bool = True) -> BrowserLocatorSpec | None:
    if raw is None:
        if required:
            raise DomainValidationError("'locator' object is required.")
        return None
    if not isinstance(raw, dict):
        raise DomainValidationError("'locator' must be an object with 'strategy' and 'value'.")
    try:
        return BrowserLocatorSpec.model_validate(raw)
    except Exception as exc:
        raise DomainValidationError(f"Invalid 'locator' specification: {exc}") from exc


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000.0, 2)


class _ManagedBrowserToolBase(ToolInterface):
    def __init__(self, manager: BrowserManager) -> None:
        self._manager = manager

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        url = parameters.get("url")
        if url:
            return str(url)
        loc = parameters.get("locator")
        if isinstance(loc, dict) and loc.get("value"):
            return f"{loc.get('strategy', 'css')}:{loc['value']}"
        sid = parameters.get("session_id")
        if sid:
            return f"session:{sid}"
        if parameters.get("session_name"):
            return str(parameters["session_name"])
        return self.definition.name


# ---------------------------------------------------------------------------
# Session Management Tools (6)
# ---------------------------------------------------------------------------


class BrowserCreateSessionTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_create_session",
        description="Launch a new isolated managed Chromium browser session.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "properties": {
                "session_name": {"type": "string", "default": "Managed Chromium Session"},
                "headless": {"type": "boolean"},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        name = str(parameters.get("session_name") or "Managed Chromium Session").strip()[:150]
        if not name:
            raise DomainValidationError("'session_name' cannot be blank.")
        headless = parameters.get("headless")
        if headless is not None and not isinstance(headless, bool):
            raise DomainValidationError("'headless' must be a boolean.")
        return {"session_name": name, "headless": headless}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        if context.dry_run:
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Dry-run validated browser session creation.",
                duration_ms=_elapsed_ms(started),
                data={"dry_run": True, **parameters},
            )
        sess = self._manager.create_session(
            session_name=parameters["session_name"],
            headless=parameters.get("headless"),
        )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Created browser session '{sess.session_name}'.",
            duration_ms=_elapsed_ms(started),
            data=sess.model_dump(mode="json"),
        )


class BrowserListSessionsTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_list_sessions",
        description="List currently managed Playwright browser sessions and active tabs.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={"type": "object", "properties": {}},
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        return {}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        sessions = self._manager.list_sessions()
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Found {len(sessions)} browser session(s).",
            duration_ms=_elapsed_ms(started),
            data={
                "count": len(sessions),
                "sessions": [s.model_dump(mode="json") for s in sessions],
            },
        )


class BrowserCreatePageTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_create_page",
        description="Open a new isolated page/tab inside an existing managed browser session.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {
                "session_id": {"type": "string"},
                "url": {"type": "string"},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        sid = _parse_uuid(parameters.get("session_id"))
        url = parameters.get("url")
        if url is not None and not isinstance(url, str):
            raise DomainValidationError("'url' must be a string.")
        return {"session_id": str(sid), "url": url.strip() if isinstance(url, str) and url.strip() else None}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        if context.dry_run:
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Dry-run validated opening new browser page.",
                duration_ms=_elapsed_ms(started),
                data={"dry_run": True, **parameters},
            )
        page_info = self._manager.create_page(
            UUID(parameters["session_id"]),
            url=parameters.get("url"),
        )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Created page '{page_info.page_id}'.",
            duration_ms=_elapsed_ms(started),
            data=page_info.model_dump(mode="json"),
        )


class BrowserSwitchPageTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_switch_page",
        description="Switch active focus to another open tab/page in a browser session.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id", "page_id"],
            "properties": {
                "session_id": {"type": "string"},
                "page_id": {"type": "string"},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        sid = _parse_uuid(parameters.get("session_id"))
        pid = _parse_optional_page_id(parameters.get("page_id"))
        if not pid:
            raise DomainValidationError("'page_id' is required.")
        return {"session_id": str(sid), "page_id": pid}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        if context.dry_run:
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Dry-run validated switching page.",
                duration_ms=_elapsed_ms(started),
                data={"dry_run": True, **parameters},
            )
        sess = self._manager.switch_page(UUID(parameters["session_id"]), page_id=parameters["page_id"])
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Switched active page to '{parameters['page_id']}'.",
            duration_ms=_elapsed_ms(started),
            data=sess.model_dump(mode="json"),
        )


class BrowserClosePageTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_close_page",
        description="Close an open tab/page in a managed browser session.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {
                "session_id": {"type": "string"},
                "page_id": {"type": "string"},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        sid = _parse_uuid(parameters.get("session_id"))
        pid = _parse_optional_page_id(parameters.get("page_id"))
        return {"session_id": str(sid), "page_id": pid}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        if context.dry_run:
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Dry-run validated closing browser page.",
                duration_ms=_elapsed_ms(started),
                data={"dry_run": True, **parameters},
            )
        sess = self._manager.close_page(UUID(parameters["session_id"]), page_id=parameters.get("page_id"))
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message="Closed browser page.",
            duration_ms=_elapsed_ms(started),
            data=sess.model_dump(mode="json"),
        )


class BrowserCloseSessionTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_close_session",
        description="Close an isolated managed browser session and release its browser process.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {"session_id": {"type": "string"}},
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        return {"session_id": str(_parse_uuid(parameters.get("session_id")))}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        if context.dry_run:
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Dry-run validated closing browser session.",
                duration_ms=_elapsed_ms(started),
                data={"dry_run": True, **parameters},
            )
        sess = self._manager.close_session(UUID(parameters["session_id"]))
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message="Closed browser session cleanly.",
            duration_ms=_elapsed_ms(started),
            data=sess.model_dump(mode="json"),
        )


# ---------------------------------------------------------------------------
# Navigation Tools (4)
# ---------------------------------------------------------------------------


class BrowserNavigateTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_navigate",
        description="Navigate a managed browser page to a validated public http/https URL (SSRF & redirect protected).",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id", "url"],
            "properties": {
                "session_id": {"type": "string"},
                "url": {"type": "string"},
                "page_id": {"type": "string"},
                "wait_until": {
                    "type": "string",
                    "enum": ["load", "domcontentloaded", "networkidle"],
                    "default": "load",
                },
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        sid = _parse_uuid(parameters.get("session_id"))
        url = parameters.get("url")
        if not isinstance(url, str) or not url.strip():
            raise DomainValidationError("'url' must be a non-empty string.")
        wait_until = str(parameters.get("wait_until") or "load").strip().lower()
        if wait_until not in {"load", "domcontentloaded", "networkidle"}:
            raise DomainValidationError("'wait_until' must be load, domcontentloaded, or networkidle.")
        return {
            "session_id": str(sid),
            "url": url.strip(),
            "page_id": _parse_optional_page_id(parameters.get("page_id")),
            "wait_until": wait_until,
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        if context.dry_run:
            self._manager.security.validate_navigation_url(parameters["url"])
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Dry-run validated URL navigation target '{parameters['url']}'.",
                duration_ms=_elapsed_ms(started),
                data={"dry_run": True, "url": parameters["url"]},
            )
        data = self._manager.navigate(
            UUID(parameters["session_id"]),
            url=parameters["url"],
            page_id=parameters.get("page_id"),
            wait_until=parameters["wait_until"],
        )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Navigated to '{data['title']}'.",
            duration_ms=_elapsed_ms(started),
            data=data,
        )


class _SimpleNavTool(_ManagedBrowserToolBase):
    _nav_action: str = "reload"

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        return {
            "session_id": str(_parse_uuid(parameters.get("session_id"))),
            "page_id": _parse_optional_page_id(parameters.get("page_id")),
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        if context.dry_run:
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Dry-run validated browser '{self._nav_action}'.",
                duration_ms=_elapsed_ms(started),
                data={"dry_run": True, **parameters},
            )
        sid = UUID(parameters["session_id"])
        pid = parameters.get("page_id")
        if self._nav_action == "go_back":
            data = self._manager.go_back(sid, page_id=pid)
        elif self._nav_action == "go_forward":
            data = self._manager.go_forward(sid, page_id=pid)
        else:
            data = self._manager.reload(sid, page_id=pid)
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Executed browser '{self._nav_action}'.",
            duration_ms=_elapsed_ms(started),
            data=data,
        )


class BrowserGoBackTool(_SimpleNavTool):
    _nav_action = "go_back"
    definition = ToolDefinition(
        name="browser_go_back",
        description="Navigate backward in the active browser tab's history.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {"session_id": {"type": "string"}, "page_id": {"type": "string"}},
        },
    )


class BrowserGoForwardTool(_SimpleNavTool):
    _nav_action = "go_forward"
    definition = ToolDefinition(
        name="browser_go_forward",
        description="Navigate forward in the active browser tab's history.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {"session_id": {"type": "string"}, "page_id": {"type": "string"}},
        },
    )


class BrowserReloadTool(_SimpleNavTool):
    _nav_action = "reload"
    definition = ToolDefinition(
        name="browser_reload",
        description="Reload the current page in a managed browser session.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {"session_id": {"type": "string"}, "page_id": {"type": "string"}},
        },
    )


# ---------------------------------------------------------------------------
# Inspection Tools (6)
# ---------------------------------------------------------------------------


class BrowserGetPageInfoTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_get_page_info",
        description="Retrieve sanitized URL, title, and loading state of the active webpage.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {"session_id": {"type": "string"}, "page_id": {"type": "string"}},
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        return {
            "session_id": str(_parse_uuid(parameters.get("session_id"))),
            "page_id": _parse_optional_page_id(parameters.get("page_id")),
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        data = self._manager.get_page_info(UUID(parameters["session_id"]), page_id=parameters.get("page_id"))
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Inspected page '{data['title']}'.",
            duration_ms=_elapsed_ms(started),
            data=data,
        )


class BrowserGetVisibleTextTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_get_visible_text",
        description="Extract bounded visible webpage text (normalized and marked as untrusted data).",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {
                "session_id": {"type": "string"},
                "page_id": {"type": "string"},
                "max_chars": {"type": "integer", "default": 3000},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        max_chars = parameters.get("max_chars", 3000)
        if not isinstance(max_chars, int) or not 100 <= max_chars <= 4000:
            raise DomainValidationError("'max_chars' must be between 100 and 4000.")
        return {
            "session_id": str(_parse_uuid(parameters.get("session_id"))),
            "page_id": _parse_optional_page_id(parameters.get("page_id")),
            "max_chars": max_chars,
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        data = self._manager.get_visible_text(
            UUID(parameters["session_id"]),
            page_id=parameters.get("page_id"),
            max_chars=parameters["max_chars"],
        )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Extracted {data['char_count']} character(s) of visible text.",
            duration_ms=_elapsed_ms(started),
            data=data,
        )


class _LimitedListInspectorTool(_ManagedBrowserToolBase):
    _inspect_kind: str = "headings"

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        limit = parameters.get("limit", 40)
        if not isinstance(limit, int) or not 1 <= limit <= 50:
            raise DomainValidationError("'limit' must be an integer between 1 and 50.")
        return {
            "session_id": str(_parse_uuid(parameters.get("session_id"))),
            "page_id": _parse_optional_page_id(parameters.get("page_id")),
            "limit": limit,
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        sid = UUID(parameters["session_id"])
        pid = parameters.get("page_id")
        lim = parameters["limit"]

        if self._inspect_kind == "headings":
            items = self._manager.get_headings(sid, page_id=pid, limit=lim)
        elif self._inspect_kind == "links":
            items = self._manager.get_links(sid, page_id=pid, limit=lim)
        elif self._inspect_kind == "buttons":
            items = self._manager.get_buttons(sid, page_id=pid, limit=lim)
        else:
            items = self._manager.get_forms(sid, page_id=pid, limit=min(lim, 15))

        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Extracted {len(items)} {self._inspect_kind} item(s).",
            duration_ms=_elapsed_ms(started),
            data={
                "untrusted_source": True,
                "prompt_injection_boundary": "untrusted_web_content",
                "count": len(items),
                self._inspect_kind: items,
            },
        )


class BrowserGetLinksTool(_LimitedListInspectorTool):
    _inspect_kind = "links"
    definition = ToolDefinition(
        name="browser_get_links",
        description="Retrieve visible bounded hyperlinks from the webpage.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {
                "session_id": {"type": "string"},
                "page_id": {"type": "string"},
                "limit": {"type": "integer", "default": 40},
            },
        },
    )


class BrowserGetHeadingsTool(_LimitedListInspectorTool):
    _inspect_kind = "headings"
    definition = ToolDefinition(
        name="browser_get_headings",
        description="Retrieve visible h1-h4 section headings from the webpage.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {
                "session_id": {"type": "string"},
                "page_id": {"type": "string"},
                "limit": {"type": "integer", "default": 40},
            },
        },
    )


class BrowserGetButtonsTool(_LimitedListInspectorTool):
    _inspect_kind = "buttons"
    definition = ToolDefinition(
        name="browser_get_buttons",
        description="Retrieve visible buttons and interactive triggers from the webpage.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {
                "session_id": {"type": "string"},
                "page_id": {"type": "string"},
                "limit": {"type": "integer", "default": 40},
            },
        },
    )


class BrowserGetFormsTool(_LimitedListInspectorTool):
    _inspect_kind = "forms"
    definition = ToolDefinition(
        name="browser_get_forms",
        description="Inspect structural HTML form fields cleanly without reading password or secret token values.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {
                "session_id": {"type": "string"},
                "page_id": {"type": "string"},
                "limit": {"type": "integer", "default": 10},
            },
        },
    )


# ---------------------------------------------------------------------------
# Interaction Tools (7)
# ---------------------------------------------------------------------------


class BrowserClickTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_click",
        description="Click a visible element matching controlled locators (submit/sensitive actions require approval).",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id", "locator"],
            "properties": {
                "session_id": {"type": "string"},
                "locator": _LOCATOR_SCHEMA,
                "page_id": {"type": "string"},
                "submit": {"type": "boolean", "default": False},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        sid = _parse_uuid(parameters.get("session_id"))
        loc = _parse_locator(parameters.get("locator"), required=True)
        return {
            "session_id": str(sid),
            "locator": loc.model_dump() if loc else None,
            "page_id": _parse_optional_page_id(parameters.get("page_id")),
            "submit": bool(parameters.get("submit", False)),
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        loc = BrowserLocatorSpec.model_validate(parameters["locator"])
        data = self._manager.click(
            UUID(parameters["session_id"]),
            locator=loc,
            page_id=parameters.get("page_id"),
            has_approval=(context.approval_id is not None),
            explicit_submit=bool(parameters.get("submit", False)),
            dry_run=context.dry_run,
        )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Clicked element ({loc.strategy}='{loc.value}').",
            duration_ms=_elapsed_ms(started),
            data=data,
        )


class BrowserFillTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_fill",
        description="Fill a visible non-sensitive text field (never auto-enters passwords or payment details).",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id", "locator", "value"],
            "properties": {
                "session_id": {"type": "string"},
                "locator": _LOCATOR_SCHEMA,
                "value": {"type": "string", "maxLength": 2000},
                "page_id": {"type": "string"},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        sid = _parse_uuid(parameters.get("session_id"))
        loc = _parse_locator(parameters.get("locator"), required=True)
        val = parameters.get("value")
        if not isinstance(val, str) or len(val) > 2000:
            raise DomainValidationError("'value' must be a string up to 2000 characters.")
        return {
            "session_id": str(sid),
            "locator": loc.model_dump() if loc else None,
            "value": val,
            "page_id": _parse_optional_page_id(parameters.get("page_id")),
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        loc = BrowserLocatorSpec.model_validate(parameters["locator"])
        data = self._manager.fill(
            UUID(parameters["session_id"]),
            locator=loc,
            value=parameters["value"],
            page_id=parameters.get("page_id"),
            dry_run=context.dry_run,
        )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Filled field ({loc.strategy}='{loc.value}').",
            duration_ms=_elapsed_ms(started),
            data=data,
        )


class BrowserSelectOptionTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_select_option",
        description="Select a permitted dropdown option on a visible form <select> element.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id", "locator", "value"],
            "properties": {
                "session_id": {"type": "string"},
                "locator": _LOCATOR_SCHEMA,
                "value": {"type": "string"},
                "page_id": {"type": "string"},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        sid = _parse_uuid(parameters.get("session_id"))
        loc = _parse_locator(parameters.get("locator"), required=True)
        val = parameters.get("value")
        if not isinstance(val, str) or not val.strip():
            raise DomainValidationError("'value' must be a non-empty string.")
        return {
            "session_id": str(sid),
            "locator": loc.model_dump() if loc else None,
            "value": val.strip(),
            "page_id": _parse_optional_page_id(parameters.get("page_id")),
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        loc = BrowserLocatorSpec.model_validate(parameters["locator"])
        data = self._manager.select_option(
            UUID(parameters["session_id"]),
            locator=loc,
            value=parameters["value"],
            page_id=parameters.get("page_id"),
            dry_run=context.dry_run,
        )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Selected option '{parameters['value']}'.",
            duration_ms=_elapsed_ms(started),
            data=data,
        )


class _CheckboxTool(_ManagedBrowserToolBase):
    _checked_value: bool = True

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        sid = _parse_uuid(parameters.get("session_id"))
        loc = _parse_locator(parameters.get("locator"), required=True)
        return {
            "session_id": str(sid),
            "locator": loc.model_dump() if loc else None,
            "page_id": _parse_optional_page_id(parameters.get("page_id")),
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        loc = BrowserLocatorSpec.model_validate(parameters["locator"])
        data = self._manager.set_checked(
            UUID(parameters["session_id"]),
            locator=loc,
            checked=self._checked_value,
            page_id=parameters.get("page_id"),
            dry_run=context.dry_run,
        )
        verb = "Checked" if self._checked_value else "Unchecked"
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"{verb} element ({loc.strategy}='{loc.value}').",
            duration_ms=_elapsed_ms(started),
            data=data,
        )


class BrowserCheckTool(_CheckboxTool):
    _checked_value = True
    definition = ToolDefinition(
        name="browser_check",
        description="Check a visible checkbox or radio option.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id", "locator"],
            "properties": {
                "session_id": {"type": "string"},
                "locator": _LOCATOR_SCHEMA,
                "page_id": {"type": "string"},
            },
        },
    )


class BrowserUncheckTool(_CheckboxTool):
    _checked_value = False
    definition = ToolDefinition(
        name="browser_uncheck",
        description="Uncheck a visible checkbox option.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id", "locator"],
            "properties": {
                "session_id": {"type": "string"},
                "locator": _LOCATOR_SCHEMA,
                "page_id": {"type": "string"},
            },
        },
    )


class BrowserPressKeyTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_press_key",
        description="Press a validated keyboard key in the browser page (submission intent requires approval).",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id", "key"],
            "properties": {
                "session_id": {"type": "string"},
                "key": {"type": "string", "enum": sorted(ALLOWED_BROWSER_KEYS)},
                "locator": _LOCATOR_SCHEMA,
                "page_id": {"type": "string"},
                "submit": {"type": "boolean", "default": False},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        sid = _parse_uuid(parameters.get("session_id"))
        key = str(parameters.get("key") or "").strip()
        if key not in ALLOWED_BROWSER_KEYS:
            raise DomainValidationError(f"'key' must be one of {sorted(ALLOWED_BROWSER_KEYS)}.")
        loc = _parse_locator(parameters.get("locator"), required=False)
        return {
            "session_id": str(sid),
            "key": key,
            "locator": loc.model_dump() if loc else None,
            "page_id": _parse_optional_page_id(parameters.get("page_id")),
            "submit": bool(parameters.get("submit", False)),
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        raw_loc = parameters.get("locator")
        loc = BrowserLocatorSpec.model_validate(raw_loc) if isinstance(raw_loc, dict) else None
        data = self._manager.press_key(
            UUID(parameters["session_id"]),
            key=parameters["key"],
            locator=loc,
            page_id=parameters.get("page_id"),
            has_approval=(context.approval_id is not None),
            submit=bool(parameters.get("submit", False)),
            dry_run=context.dry_run,
        )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Pressed key '{parameters['key']}'.",
            duration_ms=_elapsed_ms(started),
            data=data,
        )


class BrowserScrollTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_scroll",
        description="Scroll the active browser viewport vertically or horizontally.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {
                "session_id": {"type": "string"},
                "direction": {
                    "type": "string",
                    "enum": ["down", "up", "left", "right"],
                    "default": "down",
                },
                "amount": {"type": "integer", "default": 400},
                "page_id": {"type": "string"},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        sid = _parse_uuid(parameters.get("session_id"))
        direction = str(parameters.get("direction") or "down").strip().lower()
        if direction not in {"down", "up", "left", "right"}:
            raise DomainValidationError("'direction' must be down, up, left, or right.")
        amount = parameters.get("amount", 400)
        if not isinstance(amount, int) or not 50 <= amount <= 3000:
            raise DomainValidationError("'amount' must be between 50 and 3000 pixels.")
        return {
            "session_id": str(sid),
            "direction": direction,
            "amount": amount,
            "page_id": _parse_optional_page_id(parameters.get("page_id")),
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        data = self._manager.scroll(
            UUID(parameters["session_id"]),
            direction=parameters["direction"],
            amount=parameters["amount"],
            page_id=parameters.get("page_id"),
            dry_run=context.dry_run,
        )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Scrolled {parameters['direction']} ({parameters['amount']}px).",
            duration_ms=_elapsed_ms(started),
            data=data,
        )


# ---------------------------------------------------------------------------
# Capture Tools (2)
# ---------------------------------------------------------------------------


class BrowserScreenshotTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_screenshot",
        description="Capture a viewport or full-page screenshot cleanly inside storage/browser/screenshots.",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {
                "session_id": {"type": "string"},
                "page_id": {"type": "string"},
                "full_page": {"type": "boolean", "default": False},
                "image_format": {"type": "string", "enum": ["png", "jpeg"], "default": "png"},
                "prefix": {"type": "string", "default": "capture"},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        sid = _parse_uuid(parameters.get("session_id"))
        fmt = str(parameters.get("image_format") or "png").strip().lower()
        if fmt not in {"png", "jpeg"}:
            raise DomainValidationError("'image_format' must be 'png' or 'jpeg'.")
        prefix = str(parameters.get("prefix") or "capture").strip()[:40] or "capture"
        return {
            "session_id": str(sid),
            "page_id": _parse_optional_page_id(parameters.get("page_id")),
            "full_page": bool(parameters.get("full_page", False)),
            "image_format": fmt,
            "prefix": prefix,
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        data = self._manager.capture_screenshot(
            UUID(parameters["session_id"]),
            page_id=parameters.get("page_id"),
            full_page=parameters["full_page"],
            image_format=parameters["image_format"],
            prefix=parameters["prefix"],
            dry_run=context.dry_run,
        )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Captured screenshot '{data['filename']}'.",
            duration_ms=_elapsed_ms(started),
            data=data,
        )


class BrowserDownloadTool(_ManagedBrowserToolBase):
    definition = ToolDefinition(
        name="browser_download",
        description=(
            "Download a permitted document/archive via Playwright into controlled storage/browser/downloads "
            "(requires user approval; blocks executables and scripts)."
        ),
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=True,
        enabled_by_default=True,
        timeout_seconds=45.0,
        parameters_schema={
            "type": "object",
            "required": ["session_id"],
            "properties": {
                "session_id": {"type": "string"},
                "locator": _LOCATOR_SCHEMA,
                "url": {"type": "string"},
                "page_id": {"type": "string"},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        sid = _parse_uuid(parameters.get("session_id"))
        loc = _parse_locator(parameters.get("locator"), required=False)
        url = parameters.get("url")
        if url is not None and not isinstance(url, str):
            raise DomainValidationError("'url' must be a string.")
        cleaned_url = url.strip() if isinstance(url, str) and url.strip() else None
        if loc is None and cleaned_url is None:
            raise DomainValidationError("'browser_download' requires either 'locator' or 'url'.")
        return {
            "session_id": str(sid),
            "locator": loc.model_dump() if loc else None,
            "url": cleaned_url,
            "page_id": _parse_optional_page_id(parameters.get("page_id")),
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        raw_loc = parameters.get("locator")
        loc = BrowserLocatorSpec.model_validate(raw_loc) if isinstance(raw_loc, dict) else None
        data = self._manager.download_file(
            UUID(parameters["session_id"]),
            locator=loc,
            url=parameters.get("url"),
            page_id=parameters.get("page_id"),
            dry_run=context.dry_run,
        )
        msg = (
            f"Saved approved download '{data['filename']}'."
            if data.get("downloaded")
            else "Dry-run validated browser download."
        )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=msg,
            duration_ms=_elapsed_ms(started),
            data=data,
        )


def build_browser_tools(manager: BrowserManager) -> list[ToolInterface]:
    """Instantiate all 25 registered Playwright browser tools sharing one BrowserManager."""
    return [
        BrowserCreateSessionTool(manager),
        BrowserListSessionsTool(manager),
        BrowserCreatePageTool(manager),
        BrowserSwitchPageTool(manager),
        BrowserClosePageTool(manager),
        BrowserCloseSessionTool(manager),
        BrowserNavigateTool(manager),
        BrowserGoBackTool(manager),
        BrowserGoForwardTool(manager),
        BrowserReloadTool(manager),
        BrowserGetPageInfoTool(manager),
        BrowserGetVisibleTextTool(manager),
        BrowserGetLinksTool(manager),
        BrowserGetHeadingsTool(manager),
        BrowserGetButtonsTool(manager),
        BrowserGetFormsTool(manager),
        BrowserClickTool(manager),
        BrowserFillTool(manager),
        BrowserSelectOptionTool(manager),
        BrowserCheckTool(manager),
        BrowserUncheckTool(manager),
        BrowserPressKeyTool(manager),
        BrowserScrollTool(manager),
        BrowserScreenshotTool(manager),
        BrowserDownloadTool(manager),
    ]
