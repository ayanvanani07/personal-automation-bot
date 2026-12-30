"""ToolInterface wrappers exposing Phase 7 Windows application, window, and controlled input tools."""

import time
from typing import Any

from sqlalchemy.orm import Session

from app.core.constants import RiskLevel, ToolCategory
from app.core.exceptions import DomainValidationError
from app.database.session import get_session_factory
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.windows.application_catalog import ApplicationCatalogService
from app.tools.windows.application_launcher import ApplicationLauncherService
from app.tools.windows.desktop_session import DesktopSessionService
from app.tools.windows.explorer_manager import ExplorerManagerService
from app.tools.windows.keyboard_controller import (
    ALLOWED_KEYS,
    ALLOWED_SHORTCUTS,
    MAX_TYPED_TEXT_LENGTH,
    KeyboardControllerService,
)
from app.tools.windows.mouse_controller import MouseControllerService
from app.tools.windows.window_inspector import WindowInspectorService
from app.tools.windows.window_manager import WindowManagerService


def _open_optional_session() -> Session | None:
    try:
        return get_session_factory()()
    except RuntimeError:
        return None


_WINDOW_ACTIONS = {"list", "foreground", "focus", "minimize", "maximize", "restore", "close"}
_APP_ACTIONS = {
    "discover",
    "list",
    "is_running",
    "launch",
    "open_folder",
    "open_document",
    "open_url",
}
_INPUT_ACTIONS = {"type_text", "press_key", "shortcut", "move_cursor", "click", "scroll"}


class WindowsApplicationsTool(ToolInterface):
    """Discover, check, and safely launch registered Windows applications, confined folders, and safe URLs."""

    definition = ToolDefinition(
        name="windows_apps",
        description=(
            "Discover approved Windows applications, check running status, launch registered "
            "applications without shell commands, or open confined folders/documents/HTTPS URLs."
        ),
        category=ToolCategory.WINDOWS_APPLICATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        timeout_seconds=30.0,
        supported_platforms=["win32"],
        parameters_schema={
            "type": "object",
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": sorted(_APP_ACTIONS), "default": "list"},
                "application": {"type": "string"},
                "path": {"type": "string"},
                "url": {"type": "string"},
                "refresh": {"type": "boolean", "default": False},
            },
        },
    )

    def __init__(
        self,
        *,
        catalog: ApplicationCatalogService | None = None,
        launcher: ApplicationLauncherService | None = None,
        explorer: ExplorerManagerService | None = None,
    ) -> None:
        self._catalog = catalog or ApplicationCatalogService()
        self._launcher = launcher or ApplicationLauncherService(catalog=self._catalog)
        self._explorer = explorer or ExplorerManagerService()

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        for key in ("application", "path", "url", "action"):
            val = parameters.get(key)
            if val is not None:
                return str(val)
        return self.definition.name

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        action = str(parameters.get("action", "list")).strip().lower()
        if action not in _APP_ACTIONS:
            raise DomainValidationError(f"'action' must be one of {sorted(_APP_ACTIONS)}.")

        app = parameters.get("application")
        path = parameters.get("path")
        url = parameters.get("url")
        refresh = bool(parameters.get("refresh", False))

        if action in {"is_running", "launch"} and (not isinstance(app, str) or not app.strip()):
            raise DomainValidationError(f"'application' identifier is required for '{action}'.")
        if action in {"open_folder", "open_document"} and (
            not isinstance(path, str) or not path.strip()
        ):
            raise DomainValidationError(f"'path' is required for '{action}'.")
        if action == "open_url" and (not isinstance(url, str) or not url.strip()):
            raise DomainValidationError("'url' is required for 'open_url'.")

        return {
            "action": action,
            "application": app.strip() if isinstance(app, str) and app.strip() else None,
            "path": path.strip() if isinstance(path, str) and path.strip() else None,
            "url": url.strip() if isinstance(url, str) and url.strip() else None,
            "refresh": refresh,
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        action: str = parameters["action"]
        db = _open_optional_session()
        try:
            if action in {"discover", "list"}:
                summary = self._catalog.build_refresh_response(
                    db,
                    refresh=(action == "discover" or bool(parameters.get("refresh"))),
                )
                return ToolResult(
                    success=True,
                    tool_name=self.definition.name,
                    message=f"Catalog returned {summary.total} Windows application(s).",
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    data=summary.model_dump(mode="json"),
                )

            if action == "is_running":
                entry = self._catalog.resolve_application(parameters["application"], db=db)
                return ToolResult(
                    success=True,
                    tool_name=self.definition.name,
                    message=(
                        f"'{entry.display_name}' is currently running."
                        if entry.is_running
                        else f"'{entry.display_name}' is not running."
                    ),
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    data={
                        "app_id": entry.app_id,
                        "display_name": entry.display_name,
                        "is_running": entry.is_running,
                        "running_pids": entry.running_pids,
                        "executable_available": entry.executable_available,
                    },
                )

            if action == "launch":
                launch_res = self._launcher.launch_application(
                    parameters["application"],
                    db=db,
                    dry_run=context.dry_run,
                )
                return ToolResult(
                    success=True,
                    tool_name=self.definition.name,
                    message=launch_res.message,
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    data=launch_res.model_dump(mode="json"),
                )

            if action == "open_folder":
                res = self._explorer.open_folder(
                    parameters["path"],
                    context.allowed_roots,
                    dry_run=context.dry_run,
                )
                return ToolResult(
                    success=True,
                    tool_name=self.definition.name,
                    message=f"Opened folder '{res['path']}' in File Explorer.",
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    data=res,
                )

            if action == "open_document":
                res = self._explorer.open_document(
                    parameters["path"],
                    context.allowed_roots,
                    dry_run=context.dry_run,
                )
                return ToolResult(
                    success=True,
                    tool_name=self.definition.name,
                    message=f"Opened document '{res['path']}'.",
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    data=res,
                )

            url_res = self._explorer.open_url(parameters["url"], dry_run=context.dry_run)
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Opened URL '{url_res['url']}'.",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data=url_res,
            )
        finally:
            if db is not None:
                db.close()


class WindowsWindowManagerTool(ToolInterface):
    """Inspect visible desktop windows and perform identity-verified focus/resize/close actions."""

    definition = ToolDefinition(
        name="windows_windows",
        description=(
            "List visible application windows, read foreground window, or focus/minimize/"
            "maximize/restore/close verified windows (closing requires user approval)."
        ),
        category=ToolCategory.WINDOWS_WINDOW,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        timeout_seconds=30.0,
        supported_platforms=["win32"],
        parameters_schema={
            "type": "object",
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": sorted(_WINDOW_ACTIONS), "default": "list"},
                "hwnd": {"type": "integer"},
                "title_contains": {"type": "string"},
                "process_name": {"type": "string"},
                "expected_pid": {"type": "integer"},
                "expected_process_name": {"type": "string"},
            },
        },
    )

    def __init__(
        self,
        *,
        inspector: WindowInspectorService | None = None,
        manager: WindowManagerService | None = None,
    ) -> None:
        self._inspector = inspector or WindowInspectorService()
        self._manager = manager or WindowManagerService(inspector=self._inspector)

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        for key in ("hwnd", "process_name", "title_contains", "action"):
            val = parameters.get(key)
            if val is not None:
                return f"window:{val}"
        return self.definition.name

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        action = str(parameters.get("action", "list")).strip().lower()
        if action not in _WINDOW_ACTIONS:
            raise DomainValidationError(f"'action' must be one of {sorted(_WINDOW_ACTIONS)}.")

        hwnd = parameters.get("hwnd")
        if hwnd is not None and (not isinstance(hwnd, int) or hwnd <= 0):
            raise DomainValidationError("'hwnd' must be a positive integer when supplied.")

        expected_pid = parameters.get("expected_pid")
        if expected_pid is not None and (not isinstance(expected_pid, int) or expected_pid <= 0):
            raise DomainValidationError("'expected_pid' must be a positive integer.")

        title_contains = parameters.get("title_contains")
        process_name = parameters.get("process_name")
        expected_proc = parameters.get("expected_process_name")

        if action not in {"list", "foreground"} and not any(
            v is not None and str(v).strip()
            for v in (hwnd, title_contains, process_name)
        ):
            raise DomainValidationError(
                f"Window action '{action}' requires at least one of 'hwnd', 'process_name', or 'title_contains'."
            )

        return {
            "action": action,
            "hwnd": hwnd,
            "title_contains": title_contains.strip()
            if isinstance(title_contains, str) and title_contains.strip()
            else None,
            "process_name": process_name.strip()
            if isinstance(process_name, str) and process_name.strip()
            else None,
            "expected_pid": expected_pid,
            "expected_process_name": expected_proc.strip()
            if isinstance(expected_proc, str) and expected_proc.strip()
            else None,
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        action: str = parameters["action"]

        if action == "list":
            wins = self._inspector.list_windows(
                title_filter=parameters.get("title_contains"),
                process_filter=parameters.get("process_name"),
            )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Detected {len(wins)} visible desktop window(s).",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={
                    "count": len(wins),
                    "windows": [w.model_dump(mode="json") for w in wins],
                },
            )

        if action == "foreground":
            fg = self._inspector.get_foreground_window()
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Foreground window: {fg.title}" if fg else "No foreground window detected.",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={"window": fg.model_dump(mode="json") if fg else None},
            )

        result = self._manager.perform_action(
            action,
            hwnd=parameters.get("hwnd"),
            title_contains=parameters.get("title_contains"),
            process_name=parameters.get("process_name"),
            expected_pid=parameters.get("expected_pid"),
            expected_process_name=parameters.get("expected_process_name"),
            dry_run=context.dry_run,
        )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Window action '{action}' completed safely.",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            data=result,
        )


class WindowsInputControllerTool(ToolInterface):
    """Disabled-by-default, approval-gated controlled keyboard and mouse input tool."""

    definition = ToolDefinition(
        name="windows_input",
        description=(
            "Controlled bounded keyboard and mouse automation requiring explicit tool enablement, "
            "desktop session availability, non-elevated verified target window, and user approval."
        ),
        category=ToolCategory.WINDOWS_INPUT,
        default_risk=RiskLevel.HIGH,
        requires_approval_by_default=True,
        enabled_by_default=False,
        timeout_seconds=20.0,
        supported_platforms=["win32"],
        parameters_schema={
            "type": "object",
            "required": ["action", "hwnd"],
            "properties": {
                "action": {"type": "string", "enum": sorted(_INPUT_ACTIONS)},
                "hwnd": {"type": "integer"},
                "expected_pid": {"type": "integer"},
                "text": {"type": "string", "maxLength": MAX_TYPED_TEXT_LENGTH},
                "key": {"type": "string", "enum": sorted(ALLOWED_KEYS.keys())},
                "shortcut": {"type": "string", "enum": sorted(ALLOWED_SHORTCUTS.keys())},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "button": {"type": "string", "enum": ["left", "right"], "default": "left"},
                "delta": {"type": "integer"},
            },
        },
    )

    def __init__(
        self,
        *,
        window_manager: WindowManagerService | None = None,
        session_service: DesktopSessionService | None = None,
        keyboard: KeyboardControllerService | None = None,
        mouse: MouseControllerService | None = None,
    ) -> None:
        sess = session_service or DesktopSessionService()
        win_mgr = window_manager or WindowManagerService(
            inspector=WindowInspectorService(),
            session_service=sess,
        )
        self._keyboard = keyboard or KeyboardControllerService(
            window_manager=win_mgr,
            session_service=sess,
        )
        self._mouse = mouse or MouseControllerService(
            window_manager=win_mgr,
            session_service=sess,
        )

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"window:{parameters.get('hwnd')}:{parameters.get('action', 'input')}"

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        action = str(parameters.get("action", "")).strip().lower()
        if action not in _INPUT_ACTIONS:
            raise DomainValidationError(f"'action' must be one of {sorted(_INPUT_ACTIONS)}.")

        hwnd = parameters.get("hwnd")
        if not isinstance(hwnd, int) or hwnd <= 0:
            raise DomainValidationError("'hwnd' must be a positive integer.")

        expected_pid = parameters.get("expected_pid")
        if expected_pid is not None and (not isinstance(expected_pid, int) or expected_pid <= 0):
            raise DomainValidationError("'expected_pid' must be a positive integer.")

        normalized: dict[str, Any] = {
            "action": action,
            "hwnd": hwnd,
            "expected_pid": expected_pid,
        }

        if action == "type_text":
            text = parameters.get("text")
            if not isinstance(text, str) or not text or len(text) > MAX_TYPED_TEXT_LENGTH:
                raise DomainValidationError(
                    f"'text' must be 1..{MAX_TYPED_TEXT_LENGTH} characters."
                )
            normalized["text"] = text
        elif action == "press_key":
            key = str(parameters.get("key", "")).strip().lower()
            if key not in ALLOWED_KEYS:
                raise DomainValidationError(f"'key' must be one of {sorted(ALLOWED_KEYS.keys())}.")
            normalized["key"] = key
        elif action == "shortcut":
            sc = str(parameters.get("shortcut", "")).strip().lower()
            if sc not in ALLOWED_SHORTCUTS:
                raise DomainValidationError(
                    f"'shortcut' must be one of {sorted(ALLOWED_SHORTCUTS.keys())}."
                )
            normalized["shortcut"] = sc
        elif action in {"move_cursor", "click"}:
            x, y = parameters.get("x"), parameters.get("y")
            if not isinstance(x, int) or not isinstance(y, int):
                raise DomainValidationError(f"'x' and 'y' integers are required for '{action}'.")
            normalized["x"] = x
            normalized["y"] = y
            if action == "click":
                button = str(parameters.get("button", "left")).strip().lower()
                if button not in {"left", "right"}:
                    raise DomainValidationError("'button' must be 'left' or 'right'.")
                normalized["button"] = button
        elif action == "scroll":
            delta = parameters.get("delta")
            if not isinstance(delta, int) or delta == 0 or not -20 <= delta <= 20:
                raise DomainValidationError("'delta' must be a non-zero integer in [-20, 20].")
            normalized["delta"] = delta

        return normalized

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        action: str = parameters["action"]
        hwnd: int = parameters["hwnd"]
        expected_pid: int | None = parameters.get("expected_pid")

        if action == "type_text":
            data = self._keyboard.type_text(
                hwnd=hwnd,
                text=parameters["text"],
                expected_pid=expected_pid,
                dry_run=context.dry_run,
            )
        elif action == "press_key":
            data = self._keyboard.press_key(
                hwnd=hwnd,
                key=parameters["key"],
                expected_pid=expected_pid,
                dry_run=context.dry_run,
            )
        elif action == "shortcut":
            data = self._keyboard.execute_shortcut(
                hwnd=hwnd,
                shortcut=parameters["shortcut"],
                expected_pid=expected_pid,
                dry_run=context.dry_run,
            )
        elif action == "move_cursor":
            data = self._mouse.move_cursor(
                x=parameters["x"],
                y=parameters["y"],
                hwnd=hwnd,
                dry_run=context.dry_run,
            )
        elif action == "click":
            data = self._mouse.click(
                hwnd=hwnd,
                x=parameters["x"],
                y=parameters["y"],
                button=parameters.get("button", "left"),
                expected_pid=expected_pid,
                dry_run=context.dry_run,
            )
        else:
            data = self._mouse.scroll(
                hwnd=hwnd,
                delta=parameters["delta"],
                expected_pid=expected_pid,
                dry_run=context.dry_run,
            )

        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Controlled input '{action}' completed on window {hwnd}.",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            data=data,
        )
