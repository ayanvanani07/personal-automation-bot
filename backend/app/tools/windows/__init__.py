"""Modular Windows desktop automation services and platform-safe abstractions."""

from app.tools.windows.application_catalog import (
    ApplicationCatalogService,
    validate_executable_path,
)
from app.tools.windows.application_launcher import ApplicationLauncherService
from app.tools.windows.desktop_session import DesktopSessionService
from app.tools.windows.exceptions import WindowsAutomationError
from app.tools.windows.explorer_manager import ExplorerManagerService
from app.tools.windows.keyboard_controller import KeyboardControllerService
from app.tools.windows.mouse_controller import MouseControllerService
from app.tools.windows.process_inspector import (
    PROTECTED_PROCESS_NAMES,
    find_matching_processes,
    is_protected_process,
    verify_process_identity_for_termination,
)
from app.tools.windows.system_controller import (
    collect_expanded_disk_resources,
    collect_expanded_system_info,
)
from app.tools.windows.window_inspector import WindowInspectorService
from app.tools.windows.window_manager import WindowManagerService

__all__ = [
    "PROTECTED_PROCESS_NAMES",
    "ApplicationCatalogService",
    "ApplicationLauncherService",
    "DesktopSessionService",
    "ExplorerManagerService",
    "KeyboardControllerService",
    "MouseControllerService",
    "WindowInspectorService",
    "WindowManagerService",
    "WindowsAutomationError",
    "collect_expanded_disk_resources",
    "collect_expanded_system_info",
    "find_matching_processes",
    "is_protected_process",
    "validate_executable_path",
    "verify_process_identity_for_termination",
]
