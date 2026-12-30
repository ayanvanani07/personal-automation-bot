"""Safe identity-verified Windows window management (focus, resize states, and WM_CLOSE)."""

from app.core.constants import WindowsErrorCode
from app.tools.windows.desktop_session import DesktopSessionService
from app.tools.windows.exceptions import WindowsAutomationError
from app.tools.windows.schemas import WindowInfo
from app.tools.windows.window_inspector import WindowInspectorService


class WindowManagerService:
    """Perform safe desktop window operations after revalidating identity, session, and UAC status."""

    def __init__(
        self,
        *,
        inspector: WindowInspectorService,
        session_service: DesktopSessionService | None = None,
    ) -> None:
        self._inspector = inspector
        self._session = session_service or DesktopSessionService()

    def verify_target_window(
        self,
        *,
        hwnd: int | None = None,
        title_contains: str | None = None,
        process_name: str | None = None,
        expected_pid: int | None = None,
        expected_process_name: str | None = None,
        for_close: bool = False,
    ) -> WindowInfo:
        """Resolve and deterministically verify window identity before any action."""
        self._session.require_available_session()
        windows = self._inspector.list_windows(include_protected=True)

        target: WindowInfo | None = None
        if hwnd is not None:
            for win in windows:
                if win.hwnd == hwnd:
                    target = win
                    break
            if target is None:
                raise WindowsAutomationError(
                    WindowsErrorCode.WINDOW_NOT_FOUND,
                    f"Window handle '{hwnd}' is no longer open or visible.",
                    details={"hwnd": hwnd},
                )
        else:
            candidates = windows
            if process_name:
                pn_low = process_name.strip().lower()
                candidates = [
                    w
                    for w in candidates
                    if pn_low in w.process_name.lower()
                ]
            if title_contains:
                tc_low = title_contains.strip().lower()
                candidates = [w for w in candidates if tc_low in w.title.lower()]

            if not candidates:
                raise WindowsAutomationError(
                    WindowsErrorCode.WINDOW_NOT_FOUND,
                    "No matching visible application window was found.",
                    details={"title_contains": title_contains, "process_name": process_name},
                )
            if len(candidates) > 1 and expected_pid is None:
                raise WindowsAutomationError(
                    WindowsErrorCode.INPUT_VALIDATION_FAILED,
                    f"Multiple ({len(candidates)}) matching windows found; specify 'hwnd' or narrow criteria.",
                    details={"match_count": len(candidates)},
                )
            if expected_pid is not None:
                pid_matches = [w for w in candidates if w.pid == expected_pid]
                if not pid_matches:
                    raise WindowsAutomationError(
                        WindowsErrorCode.WINDOW_IDENTITY_CHANGED,
                        f"Matched windows no longer belong to expected PID {expected_pid}.",
                        details={"expected_pid": expected_pid},
                    )
                target = pid_matches[0]
            else:
                target = candidates[0]

        if expected_pid is not None and target.pid != expected_pid:
            raise WindowsAutomationError(
                WindowsErrorCode.WINDOW_IDENTITY_CHANGED,
                f"Window HWND {target.hwnd} PID changed from {expected_pid} to {target.pid}.",
                details={"hwnd": target.hwnd, "expected_pid": expected_pid, "actual_pid": target.pid},
            )
        if (
            expected_process_name
            and target.process_name.strip().lower() != expected_process_name.strip().lower()
        ):
            raise WindowsAutomationError(
                WindowsErrorCode.WINDOW_IDENTITY_CHANGED,
                f"Window process identity mismatch (expected '{expected_process_name}', got '{target.process_name}').",
                details={"hwnd": target.hwnd, "actual_process": target.process_name},
            )

        if target.is_elevated:
            raise WindowsAutomationError(
                WindowsErrorCode.PROTECTED_PROCESS,
                f"Interacting with elevated UAC window '{target.process_name}' is denied.",
                details={"hwnd": target.hwnd, "pid": target.pid},
            )

        if for_close and target.is_protected:
            raise WindowsAutomationError(
                WindowsErrorCode.PROTECTED_PROCESS,
                f"Closing protected system or desktop window '{target.process_name}' is denied.",
                details={"hwnd": target.hwnd, "pid": target.pid},
            )

        return target

    def perform_action(
        self,
        action: str,
        *,
        hwnd: int | None = None,
        title_contains: str | None = None,
        process_name: str | None = None,
        expected_pid: int | None = None,
        expected_process_name: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, object]:
        target = self.verify_target_window(
            hwnd=hwnd,
            title_contains=title_contains,
            process_name=process_name,
            expected_pid=expected_pid,
            expected_process_name=expected_process_name,
            for_close=(action == "close"),
        )
        if dry_run:
            return {
                "action": action,
                "dry_run": True,
                "window": target.model_dump(),
            }

        backend = self._inspector.backend
        if action == "focus":
            ok = backend.focus_window(target.hwnd)
        elif action == "minimize":
            ok = backend.minimize_window(target.hwnd)
        elif action == "maximize":
            ok = backend.maximize_window(target.hwnd)
        elif action == "restore":
            ok = backend.restore_window(target.hwnd)
        elif action == "close":
            ok = backend.close_window(target.hwnd)
        else:
            raise WindowsAutomationError(
                WindowsErrorCode.INPUT_VALIDATION_FAILED,
                f"Unsupported window action '{action}'.",
            )

        if not ok:
            raise WindowsAutomationError(
                WindowsErrorCode.WINDOW_OPERATION_FAILED,
                f"Window operation '{action}' failed on HWND {target.hwnd}.",
                details={"hwnd": target.hwnd, "action": action},
            )
        return {
            "action": action,
            "dry_run": False,
            "window": target.model_dump(),
        }
