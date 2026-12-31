"""Native Win32 desktop window enumeration, process association, and elevation checks."""

import ctypes
import sys
from ctypes import wintypes
from typing import Protocol

import psutil

from app.core.constants import WindowsErrorCode
from app.tools.windows.exceptions import WindowsAutomationError
from app.tools.windows.process_inspector import (
    get_protected_host_pids,
    is_protected_process,
)
from app.tools.windows.schemas import WindowBounds, WindowInfo

_PROTECTED_WINDOW_CLASSES: frozenset[str] = frozenset(
    {
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "Windows.UI.Core.CoreWindow",
    }
)

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TOKEN_QUERY = 0x0008
_TOKEN_INTEGRITY_LEVEL = 25
_SECURITY_MANDATORY_HIGH_RID = 0x00003000


class WindowBackendProtocol(Protocol):
    """Injectable Win32 window inspection & action backend for cross-platform tests."""

    def is_windows(self) -> bool: ...
    def list_windows(self) -> list[WindowInfo]: ...
    def get_foreground_hwnd(self) -> int | None: ...
    def focus_window(self, hwnd: int) -> bool: ...
    def minimize_window(self, hwnd: int) -> bool: ...
    def maximize_window(self, hwnd: int) -> bool: ...
    def restore_window(self, hwnd: int) -> bool: ...
    def close_window(self, hwnd: int) -> bool: ...


class _Win32WindowBackend:
    """Safe ctypes Win32 implementation enforcing integrity level and protected-window checks."""

    def is_windows(self) -> bool:
        return sys.platform == "win32"

    def _is_pid_elevated(self, pid: int) -> bool:
        if sys.platform != "win32" or pid <= 4:
            return True
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        advapi32 = ctypes.windll.advapi32  # type: ignore[attr-defined]
        hproc = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not hproc:
            # If we cannot open limited process token (e.g., PPL/admin), treat as protected/elevated
            return True
        htoken = wintypes.HANDLE()
        try:
            if not advapi32.OpenProcessToken(hproc, _TOKEN_QUERY, ctypes.byref(htoken)):
                return True
            needed = wintypes.DWORD(0)
            advapi32.GetTokenInformation(htoken, _TOKEN_INTEGRITY_LEVEL, None, 0, ctypes.byref(needed))
            if needed.value == 0:
                return True
            buf = (ctypes.c_ubyte * needed.value)()
            if not advapi32.GetTokenInformation(
                htoken, _TOKEN_INTEGRITY_LEVEL, buf, needed.value, ctypes.byref(needed)
            ):
                return True
            # SID_AND_ATTRIBUTES: first pointer is PSID
            psid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p)).contents
            sub_count_ptr = advapi32.GetSidSubAuthorityCount(psid)
            sub_count = ctypes.cast(sub_count_ptr, ctypes.POINTER(ctypes.c_ubyte)).contents.value
            if sub_count == 0:
                return False
            rid_ptr = advapi32.GetSidSubAuthority(psid, sub_count - 1)
            rid = ctypes.cast(rid_ptr, ctypes.POINTER(wintypes.DWORD)).contents.value
            return int(rid) >= _SECURITY_MANDATORY_HIGH_RID
        except Exception:  # noqa: BLE001 - fail closed as elevated
            return True
        finally:
            if htoken:
                kernel32.CloseHandle(htoken)
            kernel32.CloseHandle(hproc)

    def get_foreground_hwnd(self) -> int | None:
        if not self.is_windows():
            return None
        hwnd = int(ctypes.windll.user32.GetForegroundWindow())  # type: ignore[attr-defined]
        return hwnd or None

    def list_windows(self) -> list[WindowInfo]:
        if not self.is_windows():
            return []

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        fg_hwnd = self.get_foreground_hwnd()
        protected_host_pids = get_protected_host_pids()
        windows: list[WindowInfo] = []
        proc_name_cache: dict[int, str] = {}

        enum_proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _callback(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = int(user32.GetWindowTextLengthW(hwnd))
            if length <= 0:
                return True
            title_buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, title_buf, length + 1)
            title = title_buf.value.strip()
            if not title:
                return True

            class_buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, class_buf, 256)
            class_name = class_buf.value.strip()

            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pid_int = int(pid.value)

            proc_name = proc_name_cache.get(pid_int)
            if proc_name is None:
                try:
                    proc_name = psutil.Process(pid_int).name()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    proc_name = "unknown"
                proc_name_cache[pid_int] = proc_name

            if user32.IsIconic(hwnd):
                state = "minimized"
            elif user32.IsZoomed(hwnd):
                state = "maximized"
            else:
                state = "normal"

            rect = wintypes.RECT()
            bounds: WindowBounds | None = None
            if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                bounds = WindowBounds(
                    left=int(rect.left),
                    top=int(rect.top),
                    right=int(rect.right),
                    bottom=int(rect.bottom),
                    width=max(0, int(rect.right - rect.left)),
                    height=max(0, int(rect.bottom - rect.top)),
                )

            elevated = self._is_pid_elevated(pid_int)
            proc_protected, _ = is_protected_process(
                pid_int,
                proc_name,
                protected_host_pids=protected_host_pids,
            )
            is_prot = proc_protected or (class_name in _PROTECTED_WINDOW_CLASSES)

            windows.append(
                WindowInfo(
                    hwnd=int(hwnd),
                    title=title[:300],
                    class_name=class_name,
                    pid=pid_int,
                    process_name=proc_name,
                    state=state,  # type: ignore[arg-type]
                    is_foreground=(int(hwnd) == fg_hwnd),
                    is_elevated=elevated,
                    is_protected=is_prot,
                    bounds=bounds,
                )
            )
            return len(windows) < 150

        user32.EnumWindows(enum_proc_type(_callback), 0)
        return windows

    def focus_window(self, hwnd: int) -> bool:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.BringWindowToTop(hwnd)
        return bool(user32.SetForegroundWindow(hwnd)) or self.get_foreground_hwnd() == hwnd

    def minimize_window(self, hwnd: int) -> bool:
        return bool(ctypes.windll.user32.ShowWindow(hwnd, 6))  # SW_MINIMIZE

    def maximize_window(self, hwnd: int) -> bool:
        return bool(ctypes.windll.user32.ShowWindow(hwnd, 3))  # SW_MAXIMIZE

    def restore_window(self, hwnd: int) -> bool:
        return bool(ctypes.windll.user32.ShowWindow(hwnd, 9))  # SW_RESTORE

    def close_window(self, hwnd: int) -> bool:
        # Polite WM_CLOSE message only — NEVER TerminateProcess!
        _WM_CLOSE = 0x0010
        return bool(ctypes.windll.user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0))


class WindowInspectorService:
    """Discover visible Windows desktop windows and resolve unambiguous verified targets."""

    def __init__(self, backend: WindowBackendProtocol | None = None) -> None:
        self._backend = backend or _Win32WindowBackend()

    @property
    def backend(self) -> WindowBackendProtocol:
        return self._backend

    def list_windows(
        self,
        *,
        title_filter: str | None = None,
        process_filter: str | None = None,
        include_protected: bool = False,
    ) -> list[WindowInfo]:
        if not self._backend.is_windows():
            raise WindowsAutomationError(
                WindowsErrorCode.UNSUPPORTED_PLATFORM,
                "Window inspection requires Microsoft Windows.",
            )
        t_filter = title_filter.strip().lower() if title_filter and title_filter.strip() else None
        p_filter = process_filter.strip().lower() if process_filter and process_filter.strip() else None

        items = []
        for win in self._backend.list_windows():
            if not include_protected and win.is_protected and win.class_name in _PROTECTED_WINDOW_CLASSES:
                continue
            if t_filter and t_filter not in win.title.lower():
                continue
            if p_filter and p_filter not in win.process_name.lower():
                continue
            items.append(win)
        return items

    def get_foreground_window(self) -> WindowInfo | None:
        windows = self.list_windows(include_protected=True)
        for win in windows:
            if win.is_foreground:
                return win
        return None
