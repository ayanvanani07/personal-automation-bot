"""Managed Playwright browser automation package (Phase 8)."""

from app.tools.browser.browser_events import BrowserEventPublisher
from app.tools.browser.browser_factory import BrowserFactory, PlaywrightActorRuntime
from app.tools.browser.browser_manager import BrowserManager
from app.tools.browser.browser_registry import BrowserRegistry
from app.tools.browser.browser_security import BrowserSecurityService
from app.tools.browser.browser_session import BrowserSession, ManagedPage
from app.tools.browser.browser_storage import BrowserStorageService
from app.tools.browser.browser_tools import build_browser_tools
from app.tools.browser.exceptions import BrowserAutomationError

__all__ = [
    "BrowserAutomationError",
    "BrowserEventPublisher",
    "BrowserFactory",
    "BrowserManager",
    "BrowserRegistry",
    "BrowserSecurityService",
    "BrowserSession",
    "BrowserStorageService",
    "ManagedPage",
    "PlaywrightActorRuntime",
    "build_browser_tools",
]
