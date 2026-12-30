"""Confined File Explorer, document opening, and safe URL launching helpers."""

import os
import subprocess
import sys
import webbrowser
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse

from app.core.constants import WindowsErrorCode
from app.core.exceptions import DomainValidationError, PermissionDeniedError
from app.tools.filesystem import resolve_confined_path
from app.tools.windows.exceptions import WindowsAutomationError

SAFE_DOCUMENT_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".txt",
        ".md",
        ".log",
        ".csv",
        ".json",
        ".yaml",
        ".yml",
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".docx",
        ".xlsx",
        ".pptx",
    }
)

BLOCKED_EXECUTABLE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".exe",
        ".bat",
        ".cmd",
        ".ps1",
        ".vbs",
        ".js",
        ".jse",
        ".wsf",
        ".wsh",
        ".hta",
        ".msi",
        ".msc",
        ".scr",
        ".lnk",
        ".com",
        ".pif",
    }
)


class ExplorerManagerService:
    """Safely open permitted workspace folders, safe documents, and validated web URLs."""

    def __init__(
        self,
        *,
        explorer_runner: Callable[[list[str]], int | None] | None = None,
        shell_opener: Callable[[str], None] | None = None,
        url_opener: Callable[[str], bool] | None = None,
        platform_name: str | None = None,
    ) -> None:
        self._platform_name = platform_name
        self._explorer_runner = explorer_runner or self._default_explorer_runner
        self._shell_opener = shell_opener or self._default_shell_opener
        self._url_opener = url_opener or webbrowser.open

    def _current_platform(self) -> str:
        return self._platform_name or sys.platform

    def _require_windows(self) -> None:
        plat = self._current_platform()
        if plat != "win32":
            raise WindowsAutomationError(
                WindowsErrorCode.UNSUPPORTED_PLATFORM,
                f"Explorer operations require Windows (current platform: '{plat}').",
            )

    def _default_explorer_runner(self, argv: list[str]) -> int | None:
        proc = subprocess.Popen(argv, shell=False, close_fds=True)
        return proc.pid

    def _default_shell_opener(self, path_str: str) -> None:
        os.startfile(path_str)  # type: ignore[attr-defined]

    def open_folder(
        self,
        raw_path: str,
        allowed_roots: tuple[Path, ...],
        *,
        dry_run: bool = False,
    ) -> dict[str, object]:
        """Open a confined existing directory in Windows File Explorer."""
        self._require_windows()
        try:
            target = resolve_confined_path(raw_path, allowed_roots, for_mutation=False)
        except PermissionDeniedError as exc:
            raise WindowsAutomationError(
                WindowsErrorCode.FILESYSTEM_ACCESS_DENIED,
                exc.message,
                details={"path": raw_path},
            ) from exc
        except DomainValidationError as exc:
            raise WindowsAutomationError(
                WindowsErrorCode.INPUT_VALIDATION_FAILED,
                exc.message,
            ) from exc

        if not target.exists() or not target.is_dir():
            raise WindowsAutomationError(
                WindowsErrorCode.DIRECTORY_NOT_FOUND,
                f"Directory '{raw_path}' does not exist inside allowed roots.",
                details={"path": str(target)},
            )

        if dry_run:
            return {"opened": False, "dry_run": True, "path": str(target), "action": "open_folder"}

        try:
            pid = self._explorer_runner(["explorer.exe", str(target)])
        except OSError as exc:
            raise WindowsAutomationError(
                WindowsErrorCode.APPLICATION_LAUNCH_FAILED,
                f"Failed to launch File Explorer: {exc}",
            ) from exc

        return {"opened": True, "dry_run": False, "path": str(target), "pid": pid}

    def open_document(
        self,
        raw_path: str,
        allowed_roots: tuple[Path, ...],
        *,
        dry_run: bool = False,
    ) -> dict[str, object]:
        """Open a safe non-executable document inside confined workspace roots."""
        self._require_windows()
        try:
            target = resolve_confined_path(raw_path, allowed_roots, for_mutation=False)
        except PermissionDeniedError as exc:
            raise WindowsAutomationError(
                WindowsErrorCode.FILESYSTEM_ACCESS_DENIED,
                exc.message,
                details={"path": raw_path},
            ) from exc
        except DomainValidationError as exc:
            raise WindowsAutomationError(
                WindowsErrorCode.INPUT_VALIDATION_FAILED,
                exc.message,
            ) from exc

        if not target.exists() or not target.is_file():
            raise WindowsAutomationError(
                WindowsErrorCode.DIRECTORY_NOT_FOUND,
                f"Document '{raw_path}' was not found inside allowed roots.",
                details={"path": str(target)},
            )

        ext = target.suffix.lower()
        if ext in BLOCKED_EXECUTABLE_EXTENSIONS or ext not in SAFE_DOCUMENT_EXTENSIONS:
            raise WindowsAutomationError(
                WindowsErrorCode.FILESYSTEM_ACCESS_DENIED,
                f"File extension '{ext or 'none'}' cannot be opened via default document handler.",
                details={"extension": ext},
            )

        if dry_run:
            return {"opened": False, "dry_run": True, "path": str(target), "extension": ext}

        try:
            self._shell_opener(str(target))
        except OSError as exc:
            raise WindowsAutomationError(
                WindowsErrorCode.APPLICATION_LAUNCH_FAILED,
                f"Failed to open document '{target.name}': {exc}",
            ) from exc

        return {"opened": True, "dry_run": False, "path": str(target), "extension": ext}

    def open_url(self, raw_url: str, *, dry_run: bool = False) -> dict[str, object]:
        """Open only HTTP or HTTPS URLs in the system default browser."""
        self._require_windows()
        stripped = str(raw_url).strip()
        if not stripped or len(stripped) > 2048:
            raise WindowsAutomationError(
                WindowsErrorCode.INPUT_VALIDATION_FAILED,
                "URL must be between 1 and 2048 characters.",
            )
        parsed = urlparse(stripped)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise WindowsAutomationError(
                WindowsErrorCode.INPUT_VALIDATION_FAILED,
                "Only explicit http:// or https:// URLs with a valid host may be opened.",
                details={"scheme": parsed.scheme},
            )
        if dry_run:
            return {"opened": False, "dry_run": True, "url": stripped}

        ok = self._url_opener(stripped)
        if not ok:
            raise WindowsAutomationError(
                WindowsErrorCode.APPLICATION_LAUNCH_FAILED,
                "Default web browser did not accept the URL launch request.",
            )
        return {"opened": True, "dry_run": False, "url": stripped}
