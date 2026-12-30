"""Controlled virtual-screen bounded mouse controller with target verification."""

import ctypes
import sys
from typing import Protocol

from app.core.constants import WindowsErrorCode
from app.tools.windows.desktop_session import DesktopSessionService
from app.tools.windows.exceptions import WindowsAutomationError
from app.tools.windows.window_manager import WindowManagerService


class MouseBackendProtocol(Protocol):
    """Injectable cursor/click seam for deterministic automated testing."""

    def move(self, x: int, y: int) -> None: ...
    def click(self, x: int, y: int, *, button: str = "left") -> None: ...
    def scroll(self, delta: int) -> None: ...


class _Win32MouseBackend:
    def move(self, x: int, y: int) -> None:
        if sys.platform != "win32":
            return
        if not ctypes.windll.user32.SetCursorPos(int(x), int(y)):  # type: ignore[attr-defined]
            raise WindowsAutomationError(
                WindowsErrorCode.WINDOW_OPERATION_FAILED,
                "Failed to position mouse cursor inside active desktop session.",
            )

    def click(self, x: int, y: int, *, button: str = "left") -> None:
        if sys.platform != "win32":
            return
        self.move(x, y)
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        if button == "right":
            down_flag, up_flag = 0x0008, 0x0010
        else:
            down_flag, up_flag = 0x0002, 0x0004
        user32.mouse_event(down_flag, 0, 0, 0, 0)
        user32.mouse_event(up_flag, 0, 0, 0, 0)

    def scroll(self, delta: int) -> None:
        if sys.platform != "win32":
            return
        _MOUSEEVENTF_WHEEL = 0x0800
        # 120 units per standard wheel notch
        ctypes.windll.user32.mouse_event(_MOUSEEVENTF_WHEEL, 0, 0, int(delta) * 120, 0)  # type: ignore[attr-defined]


class MouseControllerService:
    """Perform virtual-screen-validated mouse actions against non-elevated Windows targets."""

    def __init__(
        self,
        *,
        window_manager: WindowManagerService,
        session_service: DesktopSessionService | None = None,
        backend: MouseBackendProtocol | None = None,
    ) -> None:
        self._windows = window_manager
        self._session = session_service or DesktopSessionService()
        self._backend = backend or _Win32MouseBackend()

    def _validate_coordinates(self, x: int, y: int) -> None:
        sess = self._session.require_available_session()
        bounds = sess.virtual_screen
        if bounds is None:
            raise WindowsAutomationError(
                WindowsErrorCode.DESKTOP_SESSION_UNAVAILABLE,
                "Virtual desktop screen bounds unavailable.",
            )
        max_x = bounds.left + bounds.width - 1
        max_y = bounds.top + bounds.height - 1
        if not (bounds.left <= x <= max_x and bounds.top <= y <= max_y):
            raise WindowsAutomationError(
                WindowsErrorCode.INVALID_SCREEN_COORDINATES,
                f"Coordinates ({x}, {y}) fall outside virtual screen bounds [{bounds.left}..{max_x}, {bounds.top}..{max_y}].",
                details={"x": x, "y": y},
            )

    def move_cursor(self, *, x: int, y: int, hwnd: int | None = None, dry_run: bool = False) -> dict[str, object]:
        self._validate_coordinates(x, y)
        if hwnd is not None:
            self._windows.verify_target_window(hwnd=hwnd)
        if dry_run:
            return {"action": "move_cursor", "x": x, "y": y, "dry_run": True}
        self._backend.move(x, y)
        return {"action": "move_cursor", "x": x, "y": y, "dry_run": False}

    def click(
        self,
        *,
        hwnd: int,
        x: int,
        y: int,
        button: str = "left",
        expected_pid: int | None = None,
        dry_run: bool = False,
    ) -> dict[str, object]:
        if button not in {"left", "right"}:
            raise WindowsAutomationError(
                WindowsErrorCode.INPUT_VALIDATION_FAILED,
                "Mouse button must be 'left' or 'right'.",
            )
        self._validate_coordinates(x, y)
        target = self._windows.verify_target_window(hwnd=hwnd, expected_pid=expected_pid)
        if dry_run:
            return {"action": "click", "hwnd": target.hwnd, "x": x, "y": y, "button": button, "dry_run": True}
        self._windows.perform_action("focus", hwnd=target.hwnd)
        self._backend.click(x, y, button=button)
        return {"action": "click", "hwnd": target.hwnd, "x": x, "y": y, "button": button, "dry_run": False}

    def scroll(
        self,
        *,
        hwnd: int,
        delta: int,
        expected_pid: int | None = None,
        dry_run: bool = False,
    ) -> dict[str, object]:
        if not -20 <= delta <= 20 or delta == 0:
            raise WindowsAutomationError(
                WindowsErrorCode.INPUT_VALIDATION_FAILED,
                "Scroll delta must be a non-zero integer between -20 and 20.",
            )
        self._session.require_available_session()
        target = self._windows.verify_target_window(hwnd=hwnd, expected_pid=expected_pid)
        if dry_run:
            return {"action": "scroll", "hwnd": target.hwnd, "delta": delta, "dry_run": True}
        self._windows.perform_action("focus", hwnd=target.hwnd)
        self._backend.scroll(delta)
        return {"action": "scroll", "hwnd": target.hwnd, "delta": delta, "dry_run": False}
