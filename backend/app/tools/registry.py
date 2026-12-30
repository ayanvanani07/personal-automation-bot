"""Tool registry synchronizing built-in tools and gating authorized execution."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.constants import IntegrationProvider
from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.integrations import (
    IntegrationManager,
    build_integration_tools,
    register_default_integrations,
)
from app.models.tool import Tool
from app.schemas.tool import ToolUpdate
from app.security.credential_manager import CredentialManager, InMemoryCredentialStore
from app.security.permission_manager import (
    ExecutionAuthorization,
    is_valid_execution_authorization,
)
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.browser.browser_manager import BrowserManager
from app.tools.browser.browser_tools import build_browser_tools
from app.tools.filesystem.directory_manager import DirectoryManagerTool
from app.tools.filesystem.file_manager import FileManagerTool
from app.tools.filesystem.file_reader import FileReaderTool
from app.tools.filesystem.file_search import FileSearchTool
from app.tools.filesystem.file_writer import FileWriterTool
from app.tools.filesystem.filesystem_inspector import FilesystemInspectorTool
from app.tools.filesystem.filesystem_organizer import FilesystemOrganizerTool
from app.tools.system.process_manager import ProcessManagerTool
from app.tools.system.resource_monitor import ResourceMonitorTool
from app.tools.system.system_info import SystemInfoTool
from app.tools.windows.windows_tools import (
    WindowsApplicationsTool,
    WindowsInputControllerTool,
    WindowsWindowManagerTool,
)
from app.utils.datetime_utils import utc_now


class ToolRegistry:
    """Registry of ToolInterface implementations with sealed execution gate."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolInterface] = {}

    def register(self, tool: ToolInterface) -> None:
        self._tools[tool.definition.name] = tool

    def get(self, name: str) -> ToolInterface:
        tool = self._tools.get(name)
        if tool is None:
            raise NotFoundError("Tool", name)
        return tool

    def list_tools(self) -> list[ToolInterface]:
        return [self._tools[name] for name in sorted(self._tools.keys())]

    def sync_to_database(self, db: Session) -> list[Tool]:
        """Ensure every registered tool has a persisted Tool row without resetting flags."""
        existing_rows = {
            row.name: row for row in db.scalars(select(Tool)).all()
        }
        now = utc_now()
        synced: list[Tool] = []

        for tool in self.list_tools():
            defn = tool.definition
            row = existing_rows.get(defn.name)
            if row is None:
                default_enabled = bool(
                    defn.enabled_by_default
                    and defn.default_risk not in {"high", "critical"}
                )
                row = Tool(
                    name=defn.name,
                    description=defn.description,
                    category=defn.category.value,
                    enabled=default_enabled,
                    configuration=None,
                )
                db.add(row)
            elif row.description != defn.description or row.category != defn.category.value:
                row.description = defn.description
                row.category = defn.category.value
                row.updated_at = now
            synced.append(row)

        db.commit()
        for row in synced:
            db.refresh(row)
        return synced

    def get_record(self, db: Session, name: str) -> Tool:
        self.get(name)
        row = db.scalar(select(Tool).where(Tool.name == name))
        if row is None:
            self.sync_to_database(db)
            row = db.scalar(select(Tool).where(Tool.name == name))
        if row is None:
            raise NotFoundError("Tool", name)
        return row

    def update_record(self, db: Session, name: str, payload: ToolUpdate) -> Tool:
        """Update operational enablement/configuration without altering built-in definition."""
        row = self.get_record(db, name)
        fields = payload.model_fields_set
        if "enabled" in fields and payload.enabled is not None:
            row.enabled = payload.enabled
        if "configuration" in fields:
            row.configuration = payload.configuration
        row.updated_at = utc_now()

        db.commit()
        db.refresh(row)
        return row

    def execute_authorized(
        self,
        tool: ToolInterface,
        authorization: ExecutionAuthorization,
        context: ToolContext,
    ) -> ToolResult:
        """Execute a tool strictly from a sealed ExecutionAuthorization issued by PermissionManager."""
        if not is_valid_execution_authorization(authorization):
            raise PermissionDeniedError("Tool execution requires a valid ExecutionAuthorization.")
        if authorization.tool_name != tool.definition.name:
            raise PermissionDeniedError(
                "Authorization tool name mismatch.",
                details={"authorized": authorization.tool_name, "requested": tool.definition.name},
            )
        if authorization.allowed_roots != context.allowed_roots or authorization.dry_run != context.dry_run:
            raise PermissionDeniedError("Execution context does not match authorization scope.")

        return tool.execute(authorization.parameters, context)


def build_default_tool_registry(
    browser_manager: BrowserManager | None = None,
    integration_manager: IntegrationManager | None = None,
) -> ToolRegistry:
    """Create the default registry with Phase 3, Phase 7, Phase 8, and Phase 10 tools."""
    registry = ToolRegistry()
    active_settings = get_settings()
    active_browser_manager = browser_manager or BrowserManager(settings=active_settings)
    active_integration_manager = integration_manager or IntegrationManager(
        settings=active_settings,
        credential_manager=CredentialManager(InMemoryCredentialStore()),
    )
    if not active_integration_manager.registry.list_adapters():
        register_default_integrations(active_integration_manager)
    else:
        for expected in (IntegrationProvider.GMAIL, IntegrationProvider.GOOGLE_CALENDAR, IntegrationProvider.GITHUB):
            try:
                active_integration_manager.registry.get(expected)
            except Exception:  # noqa: BLE001
                register_default_integrations(active_integration_manager)
                break

    tools = [
        FileReaderTool(),
        FileWriterTool(),
        FileSearchTool(),
        FileManagerTool(),
        DirectoryManagerTool(),
        FilesystemInspectorTool(),
        FilesystemOrganizerTool(),
        SystemInfoTool(),
        ResourceMonitorTool(),
        ProcessManagerTool(),
        WindowsApplicationsTool(),
        WindowsWindowManagerTool(),
        WindowsInputControllerTool(),
        *build_browser_tools(active_browser_manager),
        *build_integration_tools(active_integration_manager),
    ]
    for tool in tools:
        registry.register(tool)
    return registry
