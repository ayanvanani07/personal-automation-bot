"""Common abstract interface implemented by every Phase 10 external service integration."""

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from app.core.constants import IntegrationProvider
from app.integrations.schemas import IntegrationHealthResponse
from app.models.integration import IntegrationConnection
from app.tools.base.tool_interface import ToolInterface

if TYPE_CHECKING:
    from app.integrations.integration_manager import IntegrationManager


class IntegrationAdapter(ABC):
    """Contract all external service integrations implement for uniform registration."""

    provider: IntegrationProvider
    display_name: str
    description: str
    default_scopes: tuple[str, ...]
    allowed_scopes: tuple[str, ...]

    @abstractmethod
    def check_health(
        self,
        connection: IntegrationConnection,
        access_token: str,
    ) -> IntegrationHealthResponse:
        """Probe provider API health using the connection's live decrypted token."""

    @abstractmethod
    def build_tools(self, manager: "IntegrationManager") -> list[ToolInterface]:
        """Return ToolInterface instances exposing this integration safely through ToolRegistry."""
