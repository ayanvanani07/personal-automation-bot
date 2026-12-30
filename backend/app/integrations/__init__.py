"""Phase 10 External Integrations subsystem factory & exports."""

from app.integrations.base.integration_interface import IntegrationAdapter
from app.integrations.credential_manager import (
    IntegrationCredentialVault,
    StoredTokenBundle,
)
from app.integrations.exceptions import IntegrationError
from app.integrations.github.tools import GitHubIntegrationAdapter
from app.integrations.gmail.tools import GmailIntegrationAdapter
from app.integrations.google_calendar.tools import GoogleCalendarIntegrationAdapter
from app.integrations.integration_events import IntegrationEventPublisher
from app.integrations.integration_health import IntegrationHealthService
from app.integrations.integration_manager import IntegrationManager
from app.integrations.integration_registry import IntegrationRegistry
from app.integrations.integration_service import IntegrationService
from app.integrations.oauth_manager import OAuthManager
from app.integrations.token_manager import TokenManager
from app.tools.base.tool_interface import ToolInterface


def register_default_integrations(manager: IntegrationManager) -> IntegrationRegistry:
    """Register Gmail, Google Calendar, and GitHub adapters on the centralized registry."""
    adapters = (
        GmailIntegrationAdapter(manager),
        GoogleCalendarIntegrationAdapter(manager),
        GitHubIntegrationAdapter(manager),
    )
    for adapter in adapters:
        manager.registry.register(adapter)
    return manager.registry


def build_integration_tools(manager: IntegrationManager) -> list[ToolInterface]:
    """Build all registered integration tools from registered IntegrationAdapter instances."""
    tools: list[ToolInterface] = []
    for adapter in manager.registry.list_adapters():
        tools.extend(adapter.build_tools(manager))
    return tools


__all__ = [
    "IntegrationAdapter",
    "IntegrationCredentialVault",
    "IntegrationError",
    "IntegrationEventPublisher",
    "IntegrationHealthService",
    "IntegrationManager",
    "IntegrationRegistry",
    "IntegrationService",
    "OAuthManager",
    "StoredTokenBundle",
    "TokenManager",
    "build_integration_tools",
    "register_default_integrations",
]
