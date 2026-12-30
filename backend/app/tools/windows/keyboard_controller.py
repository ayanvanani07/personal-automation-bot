"""Restricted, bounded keyboard controller using Win32 SendInput with zero keylogging."""

import ctypes
import sys
import threading
from typing import Protocol

from app.core.constants import WindowsErrorCode
from app.tools.windows.desktop_session import DesktopSessionService
from app.tools.windows.exceptions import WindowsAutomationError
from app.tools.windows.window_manager import WindowManagerService

MAX_TYPED_TEXT_LENGTH = 200

ALLOWED_KEYS: dict[str, int] = {
    "enter": 0x0D,
    "tab": 0x09,
    "escape": 0x1B,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "home": 0x24,
    "end": 0x23,
    "page_up": 0x21,
    "page_down": 0x22,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
}

# Predefined non-privileged editing/navigation chords only (never ctrl+alt+del, win+r, etc.)
ALLOWED_SHORTCUTS: dict[str, tuple[int, ...]] = {
    "ctrl+a": (0x11, 0x41),
    "ctrl+c": (0x11, 0x43),
    "ctrl+f": (0x11, 0x46),
    "ctrl+s": (0x11, 0x53),
    "ctrl+v": (0x11, 0x56),
    "ctrl+z": (0x11, 0x5A),
    "alt+tab": (0x12, 0x09),
}


class KeyboardBackendProtocol(Protocol):
    """Injectable low-level SendInput seam for safe mocked tests."""

    def send_unicode_text(self, text: str) -> None: ...
    def send_key(self, vk_code: int) -> None: ...
    def send_shortcut(self, vk_codes: tuple[int, ...]) -> None: ...


class _Win32KeyboardBackend:
    def _send_inputs(self, inputs: list) -> None:
        if sys.platform != "win32":
            return
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        arr_type = type(inputs[0]) * len(inputs)
        arr = arr_type(*inputs)
        sent = user32.SendInput(len(inputs), arr, ctypes.sizeof(inputs[0]))
        if sent != len(inputs):
            raise WindowsAutomationError(
                WindowsErrorCode.WINDOW_OPERATION_FAILED,
                "Windows SendInput could not inject all keyboard events (session/UIPI restriction).",
            )

    def _build_kbd_input(self, *, vk: int = 0, scan: int = 0, flags: int = 0):
        class _KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", ctypes.c_ushort),
                ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
            ]

        class _MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", ctypes.c_long),
                ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong),
                ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
            ]

        class _INPUT_UNION(ctypes.Union):
            _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]

        class _INPUT(ctypes.Structure):
            _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]

        return _INPUT(
            type=1,  # INPUT_KEYBOARD
            union=_INPUT_UNION(
                ki=_KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=None)
            ),
        )

    def send_unicode_text(self, text: str) -> None:
        _KEYEVENTF_UNICODE = 0x0004
        _KEYEVENTF_KEYUP = 0x0002
        events = []
        for ch in text:
            code = ord(ch)
            events.append(self._build_kbd_input(scan=code, flags=_KEYEVENTF_UNICODE))
            events.append(
                self._build_kbd_input(scan=code, flags=_KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP)
            )
        if events:
            self._send_inputs(events)

    def send_key(self, vk_code: int) -> None:
        _KEYEVENTF_KEYUP = 0x0002
        self._send_inputs(
            [
                self._build_kbd_input(vk=vk_code, flags=0),
                self._build_kbd_input(vk=vk_code, flags=_KEYEVENTF_KEYUP),
            ]
        )

    def send_shortcut(self, vk_codes: tuple[int, ...]) -> None:
        _KEYEVENTF_KEYUP = 0x0002
        events = [self._build_kbd_input(vk=vk, flags=0) for vk in vk_codes]
        events.extend(self._build_kbd_input(vk=vk, flags=_KEYEVENTF_KEYUP) for vk in reversed(vk_codes))
        self._send_inputs(events)


class KeyboardControllerService:
    """Strictly bounded keyboard automation verifying desktop session and target window first."""

    def __init__(
        self,
        *,
        window_manager: WindowManagerService,
        session_service: DesktopSessionService | None = None,
        backend: KeyboardBackendProtocol | None = None,
    ) -> None:
        self._windows = window_manager
        self._session = session_service or DesktopSessionService()
        self._backend = backend or _Win32KeyboardBackend()

    def type_text(
        self,
        *,
        hwnd: int,
        text: str,
        expected_pid: int | None = None,
        expected_process_name: str | None = None,
        cancel_token: threading.Event | None = None,
        dry_run: bool = False,
    ) -> dict[str, object]:
        if cancel_token and cancel_token.is_set():
            raise WindowsAutomationError(WindowsErrorCode.OPERATION_CANCELLED, "Input operation cancelled.")
        if not text or len(text) > MAX_TYPED_TEXT_LENGTH:
            raise WindowsAutomationError(
                WindowsErrorCode.INPUT_VALIDATION_FAILED,
                f"Text length must be between 1 and {MAX_TYPED_TEXT_LENGTH} characters.",
            )
        if "\x00" in text:
            raise WindowsAutomationError(
                WindowsErrorCode.INPUT_VALIDATION_FAILED,
                "Null bytes are not permitted in typed text.",
            )

        self._session.require_available_session()
        target = self._windows.verify_target_window(
            hwnd=hwnd,
            expected_pid=expected_pid,
            expected_process_name=expected_process_name,
        )
        if dry_run:
            return {"action": "type_text", "hwnd": target.hwnd, "char_count": len(text), "dry_run": True}

        self._windows.perform_action("focus", hwnd=target.hwnd)
        self._backend.send_unicode_text(text)
        return {"action": "type_text", "hwnd": target.hwnd, "char_count": len(text), "dry_run": False}

    def press_key(
        self,
        *,
        hwnd: int,
        key: str,
        expected_pid: int | None = None,
        dry_run: bool = False,
    ) -> dict[str, object]:
        normalized = key.strip().lower()
        if normalized not in ALLOWED_KEYS:
            raise WindowsAutomationError(
                WindowsErrorCode.INPUT_VALIDATION_FAILED,
                f"Key '{key}' is not in the permitted key allowlist.",
                details={"allowed_keys": sorted(ALLOWED_KEYS.keys())},
            )
        self._session.require_available_session()
        target = self._windows.verify_target_window(hwnd=hwnd, expected_pid=expected_pid)
        if dry_run:
            return {"action": "press_key", "hwnd": target.hwnd, "key": normalized, "dry_run": True}

        self._windows.perform_action("focus", hwnd=target.hwnd)
        self._backend.send_key(ALLOWED_KEYS[normalized])
        return {"action": "press_key", "hwnd": target.hwnd, "key": normalized, "dry_run": False}

    def execute_shortcut(
        self,
        *,
        hwnd: int,
        shortcut: str,
        expected_pid: int | None = None,
        dry_run: bool = False,
    ) -> dict[str, object]:
        normalized = shortcut.strip().lower()
        if normalized not in ALLOWED_SHORTCUTS:
            raise WindowsAutomationError(
                WindowsErrorCode.INPUT_VALIDATION_FAILED,
                f"Shortcut '{shortcut}' is not in the permitted shortcut allowlist.",
                details={"allowed_shortcuts": sorted(ALLOWED_SHORTCUTS.keys())},
            )
        self._session.require_available_session()
        target = self._windows.verify_target_window(hwnd=hwnd, expected_pid=expected_pid)
        if dry_run:
            return {"action": "shortcut", "hwnd": target.hwnd, "shortcut": normalized, "dry_run": True}

        self._windows.perform_action("focus", hwnd=target.hwnd)
        self._backend.send_shortcut(ALLOWED_SHORTCUTS[normalized])
        return {"action": "shortcut", "hwnd": target.hwnd, "shortcut": normalized, "dry_run": False}
