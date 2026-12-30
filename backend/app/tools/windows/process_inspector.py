"""Shared process safety guards, protected process lists, and app-to-process lookup."""

import os
from pathlib import Path
from typing import Any

import psutil

from app.core.constants import WindowsErrorCode
from app.tools.windows.exceptions import WindowsAutomationError

PROTECTED_PROCESS_NAMES: frozenset[str] = frozenset(
    {
        "system",
        "system idle process",
        "registry",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "winlogon.exe",
        "services.exe",
        "lsass.exe",
        "lsm.exe",
        "svchost.exe",
        "dwm.exe",
        "fontdrvhost.exe",
        "sihost.exe",
        "taskhostw.exe",
        "explorer.exe",
        "ctfmon.exe",
        "msmpeng.exe",
        "nissrv.exe",
        "securityhealthservice.exe",
        "securityhealthsystray.exe",
        "smartscreen.exe",
        "antimalware service executable",
        "personal-automation-bot.exe",
        "electron.exe",
    }
)


def get_protected_host_pids() -> set[int]:
    """Return PIDs belonging to critical kernel/system roots, current backend, and parent desktop shell."""
    pids: set[int] = {0, 4, os.getpid()}
    try:
        current = psutil.Process(os.getpid())
        for ancestor in current.parents():
            name = (ancestor.name() or "").lower()
            # Protect the parent Electron shell hosting this desktop app if present
            if "electron" in name or "personal-automation-bot" in name or name in {"uvicorn.exe", "python.exe"}:
                pids.add(ancestor.pid)
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        pass
    return pids


def is_protected_process(pid: int, name: str | None) -> tuple[bool, str | None]:
    """Return (is_protected, reason) before any process/window termination attempt."""
    if pid <= 4:
        return True, f"PID {pid} is a critical OS system process."
    if pid == os.getpid():
        return True, "Terminating the active backend process is denied."
    if pid in get_protected_host_pids():
        return True, f"PID {pid} belongs to a protected host or desktop shell process."
    normalized = (name or "").strip().lower()
    if normalized in PROTECTED_PROCESS_NAMES:
        return True, f"Process '{name}' is on the protected system/security allow-deny guard."
    return False, None


def verify_process_identity_for_termination(
    pid: int,
    *,
    expected_name: str | None = None,
) -> dict[str, Any]:
    """Revalidate PID existence, non-protected policy, and expected process name at execution time."""
    if pid in get_protected_host_pids():
        raise WindowsAutomationError(
            WindowsErrorCode.PROTECTED_PROCESS,
            f"Process PID {pid} is protected and cannot be terminated.",
            details={"pid": pid},
        )
    try:
        proc = psutil.Process(pid)
        proc_name = proc.name()
        protected, reason = is_protected_process(pid, proc_name)
        if protected:
            raise WindowsAutomationError(
                WindowsErrorCode.PROTECTED_PROCESS,
                reason or f"Process '{proc_name}' is protected.",
                details={"pid": pid, "name": proc_name},
            )
        if expected_name and proc_name.strip().lower() != expected_name.strip().lower():
            raise WindowsAutomationError(
                WindowsErrorCode.WINDOW_IDENTITY_CHANGED,
                f"PID {pid} belongs to '{proc_name}', not expected '{expected_name}'.",
                details={"pid": pid, "expected_name": expected_name, "actual_name": proc_name},
            )
        return {"pid": proc.pid, "name": proc_name}
    except WindowsAutomationError:
        raise
    except psutil.NoSuchProcess as exc:
        raise WindowsAutomationError(
            WindowsErrorCode.PROCESS_NOT_FOUND,
            f"Process with PID {pid} was not found.",
            details={"pid": pid},
        ) from exc
    except psutil.AccessDenied as exc:
        raise WindowsAutomationError(
            WindowsErrorCode.PROCESS_ACCESS_DENIED,
            f"Access denied inspecting process PID {pid}.",
            details={"pid": pid},
        ) from exc


def find_matching_processes(
    *,
    executable_names: tuple[str, ...] = (),
    name_filter: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List processes optionally matching executable names or substring filter without opening secrets."""
    exe_targets = {item.strip().lower() for item in executable_names if item.strip()}
    sub_filter = name_filter.strip().lower() if name_filter and name_filter.strip() else None
    results: list[dict[str, Any]] = []

    for proc in psutil.process_iter(["pid", "name", "status", "memory_percent", "exe"]):
        try:
            info = proc.info
            pid = int(info["pid"])
            proc_name = str(info.get("name") or "unknown")
            low_name = proc_name.lower()
            if exe_targets and low_name not in exe_targets:
                continue
            if sub_filter and sub_filter not in low_name:
                continue
            raw_exe = info.get("exe")
            exe_name = Path(raw_exe).name if isinstance(raw_exe, str) and raw_exe else None
            protected, _ = is_protected_process(pid, proc_name)
            results.append(
                {
                    "pid": pid,
                    "name": proc_name,
                    "status": info.get("status") or "unknown",
                    "memory_percent": round(float(info.get("memory_percent") or 0.0), 2),
                    "executable_name": exe_name,
                    "is_protected": protected,
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    results.sort(key=lambda item: item["memory_percent"], reverse=True)
    return results[:limit]
