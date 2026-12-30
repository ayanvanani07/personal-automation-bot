"""Desktop session availability and virtual screen coordinate bounds verification."""

import ctypes
import sys
from typing import Protocol

from app.core.constants import WindowsErrorCode
from app.tools.windows.exceptions import WindowsAutomationError
from app.tools.windows.schemas import DesktopSessionStatus, VirtualScreenBounds
from app.utils.datetime_utils import utc_now

_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79
_DESKTOP_SWITCHDESKTOP = 0x0100


class DesktopSessionProbeProtocol(Protocol):
    """Injectable probe seam allowing unit tests to run cleanly across platforms."""

    def get_platform(self) -> str: ...
    def is_interactive_desktop_open(self) -> bool: ...
    def get_virtual_screen_bounds(self) -> VirtualScreenBounds | None: ...


class _Win32SessionProbe:
    def get_platform(self) -> str:
        return sys.platform

    def is_interactive_desktop_open(self) -> bool:
        if sys.platform != "win32":
            return False
        try:
            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
            hdesk = user32.OpenInputDesktop(0, False, _DESKTOP_SWITCHDESKTOP)
            if hdesk:
                user32.CloseDesktop(hdesk)
                return True
            # Fallback: if foreground desktop window exists even when OpenInputDesktop is restricted
            return bool(user32.GetDesktopWindow())
        except Exception:  # noqa: BLE001 - treat restricted session as unavailable
            return False

    def get_virtual_screen_bounds(self) -> VirtualScreenBounds | None:
        if sys.platform != "win32":
            return None
        try:
            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
            left = int(user32.GetSystemMetrics(_SM_XVIRTUALSCREEN))
            top = int(user32.GetSystemMetrics(_SM_YVIRTUALSCREEN))
            width = int(user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN))
            height = int(user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN))
            if width <= 0 or height <= 0:
                return None
            return VirtualScreenBounds(left=left, top=top, width=width, height=height)
        except Exception:  # noqa: BLE001 - unavailable when desktop metrics cannot be queried
            return None


class DesktopSessionService:
    """Inspect whether an interactive Windows desktop session is currently accessible."""

    def __init__(self, probe: DesktopSessionProbeProtocol | None = None) -> None:
        self._probe = probe or _Win32SessionProbe()

    def inspect_session(self) -> DesktopSessionStatus:
        plat = self._probe.get_platform()
        now = utc_now()
        if plat != "win32":
            return DesktopSessionStatus(
                platform=plat,
                is_windows=False,
                desktop_available=False,
                session_locked_or_unavailable=True,
                virtual_screen=None,
                message=f"Windows desktop automation is unsupported on platform '{plat}'.",
                checked_at=now,
            )

        is_open = self._probe.is_interactive_desktop_open()
        bounds = self._probe.get_virtual_screen_bounds() if is_open else None
        if not is_open or bounds is None:
            return DesktopSessionStatus(
                platform=plat,
                is_windows=True,
                desktop_available=False,
                session_locked_or_unavailable=True,
                virtual_screen=bounds,
                message="Interactive Windows desktop session is locked or unavailable.",
                checked_at=now,
            )

        return DesktopSessionStatus(
            platform=plat,
            is_windows=True,
            desktop_available=True,
            session_locked_or_unavailable=False,
            virtual_screen=bounds,
            message="Interactive Windows desktop session is available.",
            checked_at=now,
        )

    def require_available_session(self) -> DesktopSessionStatus:
        """Verify host is Windows with an unlocked interactive desktop, else fail closed."""
        status = self.inspect_session()
        if not status.is_windows:
            raise WindowsAutomationError(
                WindowsErrorCode.UNSUPPORTED_PLATFORM,
                status.message,
                details={"platform": status.platform},
            )
        if not status.desktop_available or status.virtual_screen is None:
            raise WindowsAutomationError(
                WindowsErrorCode.DESKTOP_SESSION_UNAVAILABLE,
                status.message,
            )
        return status
