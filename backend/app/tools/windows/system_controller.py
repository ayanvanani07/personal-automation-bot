"""Safe host telemetry collection expanding Windows hardware, disk, network, and battery stats."""

import platform
import socket
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psutil

from app.tools.windows.desktop_session import DesktopSessionService

if sys.platform == "win32":
    import winreg
else:  # pragma: no cover - non-Windows import safety
    winreg = None  # type: ignore[assignment]


def read_cpu_model_name() -> str:
    """Return human-friendly CPU brand string without leaking hardware serials."""
    if sys.platform == "win32" and winreg is not None:
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                if isinstance(value, str) and value.strip():
                    return " ".join(value.split())
        except OSError:
            pass
    fallback = platform.processor() or platform.machine()
    return fallback.strip() or "unknown"


def collect_expanded_system_info(
    session_service: DesktopSessionService | None = None,
) -> dict[str, Any]:
    """Collect normalized host OS, CPU model, session, battery, and adapter status."""
    boot_ts = psutil.boot_time()
    boot_iso = datetime.fromtimestamp(boot_ts, tz=UTC).isoformat()
    uptime_seconds = max(0.0, round(time.time() - boot_ts, 1))

    battery_payload: dict[str, Any] | None = None
    try:
        battery = psutil.sensors_battery()
        if battery is not None:
            secs = (
                int(battery.secsleft)
                if isinstance(battery.secsleft, (int, float)) and battery.secsleft >= 0
                else None
            )
            battery_payload = {
                "percent": round(float(battery.percent), 1),
                "power_plugged": bool(battery.power_plugged),
                "secs_left": secs,
            }
    except Exception:  # noqa: BLE001 - sensors unsupported on desktops without batteries
        battery_payload = None

    network_adapters: list[dict[str, Any]] = []
    try:
        stats = psutil.net_if_stats()
        for idx, (adapter_name, nic) in enumerate(sorted(stats.items())):
            if idx >= 12:
                break
            network_adapters.append(
                {
                    "name": adapter_name,
                    "is_up": bool(nic.isup),
                    "speed_mbps": int(nic.speed) if nic.speed else 0,
                }
            )
    except Exception:  # noqa: BLE001
        network_adapters = []

    sess = (session_service or DesktopSessionService()).inspect_session()
    return {
        "hostname": socket.gethostname(),
        "os_name": platform.system(),
        "os_release": platform.release(),
        "os_version": platform.version(),
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "cpu_model": read_cpu_model_name(),
        "python_version": sys.version.split()[0],
        "cpu_cores_physical": psutil.cpu_count(logical=False) or 1,
        "cpu_cores_logical": psutil.cpu_count(logical=True) or 1,
        "boot_time_utc": boot_iso,
        "uptime_seconds": uptime_seconds,
        "battery": battery_payload,
        "network_adapters": network_adapters,
        "desktop_session_available": sess.desktop_available,
    }


def collect_expanded_disk_resources(allowed_roots: tuple[Path, ...]) -> dict[str, Any]:
    """Collect CPU, virtual memory, primary disk, and bounded fixed disk partition usage."""
    cpu_percent = psutil.cpu_percent(interval=0.05)
    memory = psutil.virtual_memory()
    disk_anchor = str(allowed_roots[0]) if allowed_roots else "."
    disk = psutil.disk_usage(disk_anchor)

    partitions: list[dict[str, Any]] = []
    seen_mounts: set[str] = set()
    try:
        for part in psutil.disk_partitions(all=False):
            mount = part.mountpoint
            if mount in seen_mounts:
                continue
            if "cdrom" in (part.opts or "").lower() or not part.fstype:
                continue
            try:
                usage = psutil.disk_usage(mount)
            except OSError:
                continue
            seen_mounts.add(mount)
            partitions.append(
                {
                    "mountpoint": mount,
                    "fstype": part.fstype,
                    "total_gb": round(usage.total / (1024 * 1024 * 1024), 2),
                    "free_gb": round(usage.free / (1024 * 1024 * 1024), 2),
                    "used_percent": round(usage.percent, 1),
                }
            )
            if len(partitions) >= 8:
                break
    except Exception:  # noqa: BLE001
        partitions = []

    return {
        "cpu_percent": round(cpu_percent, 1),
        "memory_total_mb": round(memory.total / (1024 * 1024), 1),
        "memory_available_mb": round(memory.available / (1024 * 1024), 1),
        "memory_percent": round(memory.percent, 1),
        "disk_path": disk_anchor,
        "disk_total_gb": round(disk.total / (1024 * 1024 * 1024), 2),
        "disk_free_gb": round(disk.free / (1024 * 1024 * 1024), 2),
        "disk_percent": round(disk.percent, 1),
        "disk_partitions": partitions,
    }
