"""Secure no-shell application launcher backed by the validated Windows catalog."""

import subprocess
import sys
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.core.constants import WindowsErrorCode
from app.tools.windows.application_catalog import (
    ApplicationCatalogService,
    validate_executable_path,
)
from app.tools.windows.exceptions import WindowsAutomationError
from app.tools.windows.schemas import ApplicationLaunchResult


class ApplicationLauncherService:
    """Launch approved Windows applications safely without shell=True or arbitrary CLI flags."""

    def __init__(
        self,
        *,
        catalog: ApplicationCatalogService,
        process_launcher: Callable[[list[str]], int] | None = None,
        platform_name: str | None = None,
    ) -> None:
        self._catalog = catalog
        self._process_launcher = process_launcher or self._default_launch
        self._platform_name = platform_name

    def _default_launch(self, argv: list[str]) -> int:
        # Strictly shell=False with single validated executable and zero extra arguments
        proc = subprocess.Popen(argv, shell=False, close_fds=True)
        return int(proc.pid)

    def launch_application(
        self,
        application: str,
        *,
        db: Session | None = None,
        dry_run: bool = False,
    ) -> ApplicationLaunchResult:
        """Validate catalog registration, check executable integrity, and launch securely."""
        plat = self._platform_name or sys.platform
        if plat != "win32":
            raise WindowsAutomationError(
                WindowsErrorCode.UNSUPPORTED_PLATFORM,
                f"Application launching requires Windows (current platform: '{plat}').",
            )

        entry = self._catalog.resolve_application(application, db=db)
        if not entry.enabled:
            raise WindowsAutomationError(
                WindowsErrorCode.APPLICATION_NOT_REGISTERED,
                f"Application '{entry.display_name}' is disabled in configuration.",
                details={"app_id": entry.app_id},
            )
        if not entry.executable_path:
            raise WindowsAutomationError(
                WindowsErrorCode.EXECUTABLE_NOT_FOUND,
                f"No executable path recorded for '{entry.display_name}'.",
                details={"app_id": entry.app_id},
            )

        resolved_exe = validate_executable_path(entry.executable_path, require_exists=True)

        if dry_run:
            return ApplicationLaunchResult(
                app_id=entry.app_id,
                display_name=entry.display_name,
                launched=False,
                already_running=entry.is_running,
                pid=entry.running_pids[0] if entry.running_pids else None,
                message=f"Dry-run verified '{entry.display_name}' executable readiness.",
            )

        try:
            pid = self._process_launcher([str(resolved_exe)])
        except OSError as exc:
            raise WindowsAutomationError(
                WindowsErrorCode.APPLICATION_LAUNCH_FAILED,
                f"Failed to launch '{entry.display_name}': {exc}",
                details={"app_id": entry.app_id},
            ) from exc

        return ApplicationLaunchResult(
            app_id=entry.app_id,
            display_name=entry.display_name,
            launched=True,
            already_running=entry.is_running,
            pid=pid,
            message=f"Launched '{entry.display_name}' (PID {pid}).",
        )
