"""Shared FastAPI request dependencies."""

from collections.abc import Generator

from fastapi import Query, Request
from sqlalchemy.orm import Session

from app.ai import AIProviderManager
from app.ai.orchestration import AIOrchestrator
from app.automation.engine import AutomationEngine
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.events.event_manager import EventManager
from app.integrations import IntegrationManager, IntegrationService
from app.memory import MemoryManager, MemoryService
from app.scheduling import NaturalLanguageSchedulePlanner, SchedulerManager
from app.schemas.common import PaginationParams
from app.security.credential_manager import CredentialManager
from app.security.permission_manager import PermissionManager
from app.tools.browser.browser_manager import BrowserManager
from app.tools.registry import ToolRegistry
from app.workflow_intelligence import WorkflowAnalyzer


def get_app_settings(request: Request) -> Settings:
    """Return active Settings bound to the FastAPI app or fallback to cached settings."""
    app_settings: Settings | None = getattr(request.app.state, "settings", None)
    return app_settings or get_settings()


def get_db_session() -> Generator[Session, None, None]:
    """Yield a scoped SQLAlchemy session."""
    yield from get_db()


def get_pagination_params(
    limit: int = Query(default=20, ge=1, le=100, description="Maximum items to return."),
    offset: int = Query(default=0, ge=0, description="Number of items to skip."),
) -> PaginationParams:
    """Parse and validate query pagination parameters."""
    return PaginationParams(limit=limit, offset=offset)


def get_tool_registry(request: Request) -> ToolRegistry:
    """Return the active ToolRegistry attached to application state."""
    return request.app.state.tool_registry


def get_event_manager(request: Request) -> EventManager:
    """Return the active EventManager attached to application state."""
    return request.app.state.event_manager


def get_credential_manager(request: Request) -> CredentialManager:
    """Return the active CredentialManager attached to application state."""
    return request.app.state.credential_manager


def get_ai_provider_manager(request: Request) -> AIProviderManager:
    """Return the active AIProviderManager attached to application state."""
    return request.app.state.ai_provider_manager


def get_ai_orchestrator(request: Request) -> AIOrchestrator:
    """Return the active AIOrchestrator attached to application state."""
    return request.app.state.ai_orchestrator


def get_automation_engine(request: Request) -> AutomationEngine:
    """Return the active AutomationEngine attached to application state."""
    return request.app.state.automation_engine


def get_browser_manager(request: Request) -> BrowserManager:
    """Return the active BrowserManager attached to application state."""
    return request.app.state.browser_manager


def get_scheduler_manager(request: Request) -> SchedulerManager:
    """Return the active SchedulerManager attached to application state."""
    return request.app.state.scheduler_manager


def get_schedule_planner(request: Request) -> NaturalLanguageSchedulePlanner:
    """Return the active NaturalLanguageSchedulePlanner attached to application state."""
    return request.app.state.schedule_planner


def get_integration_manager(request: Request) -> IntegrationManager:
    """Return the active IntegrationManager attached to application state."""
    return request.app.state.integration_manager


def get_integration_service(request: Request) -> IntegrationService:
    """Return the active IntegrationService attached to application state."""
    return request.app.state.integration_service


def get_permission_manager(request: Request) -> PermissionManager:
    """Return the active PermissionManager attached to application state."""
    return request.app.state.permission_manager


def get_memory_manager(request: Request) -> MemoryManager:
    """Return the active MemoryManager attached to application state."""
    return request.app.state.memory_manager


def get_memory_service(request: Request) -> MemoryService:
    """Return the active MemoryService attached to application state."""
    return request.app.state.memory_service


def get_workflow_analyzer(request: Request) -> WorkflowAnalyzer:
    """Return the active WorkflowAnalyzer attached to application state."""
    return request.app.state.workflow_analyzer
