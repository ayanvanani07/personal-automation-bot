"""Read-only tool discovery bridge exposing minimal safe schemas to AI orchestration."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.orchestration.ports import ToolCatalogPort
from app.ai.orchestration.schemas import ToolSummaryForAI
from app.core.constants import OrchestrationIntent
from app.models.tool import Tool

_INTENT_TOOL_MAP: dict[OrchestrationIntent, tuple[str, ...]] = {
    OrchestrationIntent.OPEN_APPLICATION: (
        "windows_apps",
        "windows_windows",
        "process_manager",
    ),
    OrchestrationIntent.FILE_OPERATION: (
        "file_reader",
        "file_search",
        "file_writer",
        "file_manager",
        "filesystem_inspector",
        "filesystem_organizer",
        "windows_apps",
    ),
    OrchestrationIntent.DIRECTORY_OPERATION: (
        "directory_manager",
        "file_search",
        "file_manager",
        "filesystem_inspector",
        "filesystem_organizer",
        "windows_apps",
    ),
    OrchestrationIntent.SYSTEM_INFORMATION: (
        "system_info",
        "resource_monitor",
    ),
    OrchestrationIntent.PROCESS_INFORMATION: (
        "process_manager",
        "windows_windows",
    ),
    OrchestrationIntent.BROWSER_TASK: (
        "browser_create_session",
        "browser_list_sessions",
        "browser_create_page",
        "browser_switch_page",
        "browser_close_page",
        "browser_close_session",
        "browser_navigate",
        "browser_go_back",
        "browser_go_forward",
        "browser_reload",
        "browser_get_page_info",
        "browser_get_visible_text",
        "browser_get_links",
        "browser_get_headings",
        "browser_get_buttons",
        "browser_get_forms",
        "browser_click",
        "browser_fill",
        "browser_select_option",
        "browser_check",
        "browser_uncheck",
        "browser_press_key",
        "browser_scroll",
        "browser_screenshot",
        "browser_download",
    ),
}

_FUTURE_PHASE_INTENTS: frozenset[OrchestrationIntent] = frozenset(
    {
        OrchestrationIntent.EMAIL_TASK,
        OrchestrationIntent.CALENDAR_TASK,
        OrchestrationIntent.REMINDER_TASK,
    }
)


class ToolDiscoveryService:
    """Inspect enabled tools via ToolCatalogPort without mutating permissions or executing tools."""

    def __init__(self, tool_catalog: ToolCatalogPort) -> None:
        self._catalog = tool_catalog

    def _load_db_enabled_map(self, db: Session) -> dict[str, bool]:
        rows = list(db.scalars(select(Tool)).all())
        return {row.name: bool(row.enabled) for row in rows}

    def list_tool_summaries(
        self,
        db: Session,
        *,
        include_disabled: bool = False,
    ) -> list[ToolSummaryForAI]:
        """Return safe read-only metadata and parameter schemas for registered tools."""
        enabled_map = self._load_db_enabled_map(db)
        summaries: list[ToolSummaryForAI] = []

        for tool in self._catalog.list_static_tools():
            is_enabled = enabled_map.get(tool.name, True)
            if not include_disabled and not is_enabled:
                continue
            summaries.append(tool.model_copy(update={"enabled": is_enabled}))
        return summaries

    def discover_for_intent(
        self,
        db: Session,
        intent: OrchestrationIntent,
        *,
        include_disabled: bool = False,
    ) -> list[ToolSummaryForAI]:
        """Return the minimum set of registered tools relevant to a classified intent."""
        if intent in {
            OrchestrationIntent.GENERAL_QUESTION,
            OrchestrationIntent.CLARIFICATION_REQUIRED,
            OrchestrationIntent.UNSUPPORTED_REQUEST,
        }:
            return []

        if intent in _FUTURE_PHASE_INTENTS:
            return []

        all_tools = self.list_tool_summaries(db, include_disabled=include_disabled)
        preferred_names = _INTENT_TOOL_MAP.get(intent)
        if preferred_names is None:
            # MULTI_STEP_TASK / WORKFLOW_REQUEST may combine across enabled workspace tools.
            return all_tools

        preferred_set = set(preferred_names)
        return [tool for tool in all_tools if tool.name in preferred_set]

    def is_future_phase_intent(self, intent: OrchestrationIntent) -> bool:
        """Return True when the intent targets external integrations reserved for later phases."""
        return intent in _FUTURE_PHASE_INTENTS
