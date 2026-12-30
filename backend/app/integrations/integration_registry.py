"""Registry for Phase 10 external service IntegrationAdapter instances."""

from app.core.constants import IntegrationErrorCode, IntegrationProvider
from app.integrations.base.integration_interface import IntegrationAdapter
from app.integrations.exceptions import IntegrationError


class IntegrationRegistry:
    """Register and retrieve IntegrationAdapter implementations cleanly."""

    def __init__(self) -> None:
        self._adapters: dict[IntegrationProvider, IntegrationAdapter] = {}

    def register(self, adapter: IntegrationAdapter) -> None:
        if adapter.provider in self._adapters:
            raise ValueError(f"Duplicate integration registration for '{adapter.provider.value}'.")
        self._adapters[adapter.provider] = adapter

    def get(self, provider: IntegrationProvider) -> IntegrationAdapter:
        adapter = self._adapters.get(provider)
        if adapter is None:
            raise IntegrationError(
                IntegrationErrorCode.INTEGRATION_NOT_FOUND,
                f"Integration provider '{provider.value}' is not registered.",
                provider=provider.value,
            )
        return adapter

    def list_adapters(self) -> list[IntegrationAdapter]:
        return [self._adapters[k] for k in sorted(self._adapters.keys(), key=lambda p: p.value)]
