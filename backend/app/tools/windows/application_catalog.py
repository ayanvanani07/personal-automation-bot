"""Bounded Windows application catalog discovery, custom app persistence, and exe validation."""

import os
import re
import sys
from pathlib import Path
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import WindowsErrorCode
from app.core.security import has_unsafe_path_syntax
from app.models.windows_app import WindowsApplicationDefinition
from app.tools.windows._lnk_parser import read_lnk_target_path
from app.tools.windows.exceptions import WindowsAutomationError
from app.tools.windows.process_inspector import find_matching_processes
from app.tools.windows.schemas import (
    ApplicationCatalogEntry,
    ApplicationCatalogResponse,
    CatalogRefreshResponse,
    CustomApplicationCreate,
)
from app.utils.datetime_utils import utc_now

if sys.platform == "win32":
    import winreg
else:  # pragma: no cover - non-Windows safe import
    winreg = None  # type: ignore[assignment]

_MAX_DISCOVERED_ENTRIES = 120
_MAX_SHORTCUT_FILES = 200
_MAX_SHORTCUT_DEPTH = 3

# Block interpreters, shells, LOLBins, and destructive system binaries even if present on disk.
DISALLOWED_EXECUTABLE_NAMES: frozenset[str] = frozenset(
    {
        "cmd.exe",
        "powershell.exe",
        "pwsh.exe",
        "wscript.exe",
        "cscript.exe",
        "mshta.exe",
        "regsvr32.exe",
        "rundll32.exe",
        "certutil.exe",
        "bitsadmin.exe",
        "schtasks.exe",
        "sc.exe",
        "reg.exe",
        "net.exe",
        "net1.exe",
        "bcdedit.exe",
        "diskpart.exe",
        "taskkill.exe",
        "runas.exe",
        "wmic.exe",
    }
)

_ID_SANITIZE_RE = re.compile(r"[^a-z0-9._-]+")


def normalize_app_id(raw_name: str) -> str:
    """Normalize an application name into a deterministic catalog identifier."""
    cleaned = _ID_SANITIZE_RE.sub("_", raw_name.strip().lower()).strip("_.-")
    return cleaned[:100] or "app"


def validate_executable_path(
    raw_path: str,
    *,
    require_exists: bool = False,
) -> Path:
    """Strictly validate that raw_path references a safe `.exe` file with no shell/script tricks."""
    stripped = str(raw_path).strip().strip('"')
    if not stripped:
        raise WindowsAutomationError(
            WindowsErrorCode.INPUT_VALIDATION_FAILED,
            "Executable path cannot be empty.",
        )
    if has_unsafe_path_syntax(stripped):
        raise WindowsAutomationError(
            WindowsErrorCode.FILESYSTEM_ACCESS_DENIED,
            "Unsafe executable path syntax or device reference is not permitted.",
            details={"path": stripped},
        )
    expanded = Path(os.path.expandvars(stripped)).expanduser()
    if expanded.suffix.lower() != ".exe":
        raise WindowsAutomationError(
            WindowsErrorCode.APPLICATION_NOT_REGISTERED,
            f"Only explicit '.exe' application binaries are permitted (got '{expanded.suffix or 'none'}').",
            details={"executable": expanded.name},
        )
    if expanded.name.lower() in DISALLOWED_EXECUTABLE_NAMES:
        raise WindowsAutomationError(
            WindowsErrorCode.APPLICATION_NOT_REGISTERED,
            f"Executable '{expanded.name}' is restricted by security policy.",
            details={"executable": expanded.name},
        )
    resolved = expanded.resolve(strict=False)
    if require_exists:
        try:
            exists = resolved.is_file()
        except OSError:
            exists = False
        if not exists:
            raise WindowsAutomationError(
                WindowsErrorCode.EXECUTABLE_NOT_FOUND,
                f"Registered executable '{resolved.name}' was not found on disk.",
                details={"executable": resolved.name},
            )
    return resolved


class ApplicationDiscoveryBackendProtocol(Protocol):
    """Injectable discovery seam for testing without relying on host Start Menu/Registry state."""

    def is_windows(self) -> bool: ...
    def discover_entries(self) -> list[ApplicationCatalogEntry]: ...


class _DefaultWindowsCatalogBackend:
    """Bounded read-only discovery across curated apps, App Paths registry, and Start Menu shortcuts."""

    def is_windows(self) -> bool:
        return sys.platform == "win32"

    def _curated_candidates(self) -> list[tuple[str, str, str, list[Path], list[str]]]:
        local_app = Path(os.environ.get("LOCALAPPDATA", r"C:\Users\Public\AppData\Local"))
        prog_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        prog_files_x86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        win_dir = Path(os.environ.get("SystemRoot", r"C:\Windows"))

        return [
            (
                "notepad",
                "Notepad",
                "utility",
                [win_dir / "System32" / "notepad.exe", win_dir / "notepad.exe"],
                ["notepad.exe", "text editor"],
            ),
            (
                "calculator",
                "Calculator",
                "utility",
                [win_dir / "System32" / "calc.exe"],
                ["calc", "calc.exe"],
            ),
            (
                "paint",
                "Paint",
                "creative",
                [win_dir / "System32" / "mspaint.exe"],
                ["mspaint", "mspaint.exe"],
            ),
            (
                "explorer",
                "File Explorer",
                "system",
                [win_dir / "explorer.exe"],
                ["file explorer", "explorer.exe"],
            ),
            (
                "chrome",
                "Google Chrome",
                "browser",
                [
                    prog_files / "Google" / "Chrome" / "Application" / "chrome.exe",
                    prog_files_x86 / "Google" / "Chrome" / "Application" / "chrome.exe",
                    local_app / "Google" / "Chrome" / "Application" / "chrome.exe",
                ],
                ["google chrome", "chrome.exe"],
            ),
            (
                "edge",
                "Microsoft Edge",
                "browser",
                [
                    prog_files_x86 / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                    prog_files / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                ],
                ["msedge", "microsoft edge", "msedge.exe"],
            ),
            (
                "firefox",
                "Mozilla Firefox",
                "browser",
                [
                    prog_files / "Mozilla Firefox" / "firefox.exe",
                    prog_files_x86 / "Mozilla Firefox" / "firefox.exe",
                ],
                ["firefox.exe", "mozilla firefox"],
            ),
            (
                "vscode",
                "Visual Studio Code",
                "development",
                [
                    local_app / "Programs" / "Microsoft VS Code" / "Code.exe",
                    prog_files / "Microsoft VS Code" / "Code.exe",
                ],
                ["visual studio code", "vs code", "code", "code.exe"],
            ),
        ]

    def _scan_registry_app_paths(self) -> list[tuple[str, str, Path]]:
        discovered: list[tuple[str, str, Path]] = []
        if winreg is None:
            return discovered
        subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, subkey) as root_key:
                    index = 0
                    while len(discovered) < 60:
                        try:
                            name = winreg.EnumKey(root_key, index)
                            index += 1
                        except OSError:
                            break
                        if not name.lower().endswith(".exe"):
                            continue
                        try:
                            with winreg.OpenKey(root_key, name) as app_key:
                                raw_val, _ = winreg.QueryValueEx(app_key, "")
                        except OSError:
                            continue
                        if not isinstance(raw_val, str) or not raw_val.strip():
                            continue
                        try:
                            validated = validate_executable_path(raw_val, require_exists=True)
                        except WindowsAutomationError:
                            continue
                        stem = Path(name).stem
                        discovered.append((normalize_app_id(stem), stem.replace("_", " ").title(), validated))
            except OSError:
                continue
        return discovered

    def _scan_start_menu_shortcuts(self) -> list[tuple[str, str, Path]]:
        found: list[tuple[str, str, Path]] = []
        roots: list[Path] = []
        app_data = os.environ.get("APPDATA")
        program_data = os.environ.get("ProgramData")
        if app_data:
            roots.append(Path(app_data) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
        if program_data:
            roots.append(Path(program_data) / "Microsoft" / "Windows" / "Start Menu" / "Programs")

        inspected_files = 0
        for root in roots:
            try:
                if not root.is_dir():
                    continue
                walker = os.walk(root, onerror=lambda _err: None)
                for dirpath, _dirnames, filenames in walker:
                    try:
                        rel_parts = Path(dirpath).relative_to(root).parts
                        if len(rel_parts) > _MAX_SHORTCUT_DEPTH:
                            continue
                        for filename in sorted(filenames):
                            if not filename.lower().endswith(".lnk"):
                                continue
                            inspected_files += 1
                            if inspected_files > _MAX_SHORTCUT_FILES:
                                return found
                            lower_stem = filename[:-4].lower()
                            if "uninstall" in lower_stem or "readme" in lower_stem or "help" in lower_stem:
                                continue
                            target = read_lnk_target_path(Path(dirpath) / filename)
                            if not target:
                                continue
                            try:
                                validated = validate_executable_path(target, require_exists=True)
                            except WindowsAutomationError:
                                continue
                            display_name = filename[:-4].strip()
                            found.append((normalize_app_id(display_name), display_name, validated))
                            if len(found) >= 60:
                                return found
                    except OSError:
                        continue
            except OSError:
                continue
        return found

    def discover_entries(self) -> list[ApplicationCatalogEntry]:
        if not self.is_windows():
            return []

        by_id: dict[str, ApplicationCatalogEntry] = {}
        seen_paths: set[str] = set()

        # 1. Curated built-in definitions
        for app_id, display_name, category, candidates, aliases in self._curated_candidates():
            resolved_exe: Path | None = None
            for candidate in candidates:
                try:
                    resolved = validate_executable_path(str(candidate), require_exists=True)
                    resolved_exe = resolved
                    break
                except WindowsAutomationError:
                    continue
            exe_key = str(resolved_exe).lower() if resolved_exe else None
            if exe_key:
                seen_paths.add(exe_key)
            by_id[app_id] = ApplicationCatalogEntry(
                app_id=app_id,
                display_name=display_name,
                source_type="builtin",
                category=category,
                executable_available=resolved_exe is not None,
                executable_path=str(resolved_exe) if resolved_exe else str(candidates[0]),
                executable_name=resolved_exe.name if resolved_exe else candidates[0].name,
                aliases=aliases,
                description=f"Built-in Windows application catalog entry for {display_name}.",
            )

        # 2. Windows Registry App Paths
        for raw_id, display_name, exe_path in self._scan_registry_app_paths():
            if len(by_id) >= _MAX_DISCOVERED_ENTRIES:
                break
            exe_key = str(exe_path).lower()
            if exe_key in seen_paths or raw_id in by_id:
                continue
            seen_paths.add(exe_key)
            by_id[raw_id] = ApplicationCatalogEntry(
                app_id=raw_id,
                display_name=display_name,
                source_type="installed",
                category="application",
                executable_available=True,
                executable_path=str(exe_path),
                executable_name=exe_path.name,
                aliases=[display_name.lower(), exe_path.stem.lower()],
                description=f"Discovered via Windows App Paths ({exe_path.name}).",
            )

        # 3. Bounded Start Menu `.lnk` shortcuts
        for raw_id, display_name, exe_path in self._scan_start_menu_shortcuts():
            if len(by_id) >= _MAX_DISCOVERED_ENTRIES:
                break
            exe_key = str(exe_path).lower()
            if exe_key in seen_paths or raw_id in by_id:
                continue
            seen_paths.add(exe_key)
            by_id[raw_id] = ApplicationCatalogEntry(
                app_id=raw_id,
                display_name=display_name,
                source_type="shortcut",
                category="application",
                executable_available=True,
                executable_path=str(exe_path),
                executable_name=exe_path.name,
                aliases=[display_name.lower(), exe_path.stem.lower()],
                description=f"Discovered via Start Menu shortcut ({exe_path.name}).",
            )

        return sorted(by_id.values(), key=lambda item: item.display_name.lower())


class ApplicationCatalogService:
    """Manage curated, discovered, and user-registered Windows applications safely."""

    def __init__(self, backend: ApplicationDiscoveryBackendProtocol | None = None) -> None:
        self._backend = backend or _DefaultWindowsCatalogBackend()
        self._cached_discovered: list[ApplicationCatalogEntry] | None = None

    def refresh_cache(self) -> list[ApplicationCatalogEntry]:
        """Re-scan bounded discovery sources without modifying the host."""
        self._cached_discovered = self._backend.discover_entries()
        return list(self._cached_discovered)

    def _get_discovered(self) -> list[ApplicationCatalogEntry]:
        if self._cached_discovered is None:
            return self.refresh_cache()
        return list(self._cached_discovered)

    def _load_custom_entries(self, db: Session | None) -> list[ApplicationCatalogEntry]:
        if db is None:
            return []
        rows = list(db.scalars(select(WindowsApplicationDefinition)).all())
        custom_entries: list[ApplicationCatalogEntry] = []
        for row in rows:
            exe_available = False
            exe_name: str | None = None
            try:
                validated = validate_executable_path(row.executable_path, require_exists=True)
                exe_available = True
                exe_name = validated.name
            except WindowsAutomationError:
                exe_name = Path(row.executable_path).name
            custom_entries.append(
                ApplicationCatalogEntry(
                    app_id=row.app_id,
                    display_name=row.display_name,
                    source_type="custom",
                    category=row.category,
                    executable_available=exe_available,
                    executable_path=row.executable_path,
                    executable_name=exe_name,
                    aliases=list(row.aliases or []),
                    description=row.description,
                    enabled=bool(row.enabled),
                )
            )
        return custom_entries

    def list_entries(
        self,
        db: Session | None = None,
        *,
        refresh: bool = False,
        include_running_status: bool = True,
    ) -> list[ApplicationCatalogEntry]:
        if not self._backend.is_windows() and not refresh and self._cached_discovered is None:
            self._cached_discovered = []

        discovered = self.refresh_cache() if refresh else self._get_discovered()
        merged: dict[str, ApplicationCatalogEntry] = {
            entry.app_id: entry for entry in discovered
        }
        for custom in self._load_custom_entries(db):
            merged[custom.app_id] = custom

        entries = list(merged.values())
        if include_running_status and entries:
            exe_names = tuple(
                entry.executable_name for entry in entries if entry.executable_name
            )
            running_procs = find_matching_processes(
                executable_names=exe_names,
                limit=200,
                include_details=False,
            )
            pids_by_exe: dict[str, list[int]] = {}
            for proc in running_procs:
                key = str(proc["name"]).lower()
                pids_by_exe.setdefault(key, []).append(int(proc["pid"]))
            enriched: list[ApplicationCatalogEntry] = []
            for entry in entries:
                exe_key = (entry.executable_name or "").lower()
                pids = pids_by_exe.get(exe_key, [])
                enriched.append(
                    entry.model_copy(update={"is_running": bool(pids), "running_pids": pids})
                )
            entries = enriched

        return sorted(entries, key=lambda item: item.display_name.lower())

    def resolve_application(
        self,
        identifier: str,
        db: Session | None = None,
    ) -> ApplicationCatalogEntry:
        """Resolve an app_id, display name, or alias strictly against registered catalog entries."""
        if not self._backend.is_windows():
            raise WindowsAutomationError(
                WindowsErrorCode.UNSUPPORTED_PLATFORM,
                "Windows application discovery requires Microsoft Windows.",
            )
        target = identifier.strip().lower()
        if not target:
            raise WindowsAutomationError(
                WindowsErrorCode.INPUT_VALIDATION_FAILED,
                "Application identifier cannot be blank.",
            )
        entries = self.list_entries(db, include_running_status=True)
        for entry in entries:
            if entry.app_id.lower() == target or entry.display_name.lower() == target:
                return entry
            if any(alias.strip().lower() == target for alias in entry.aliases):
                return entry
        raise WindowsAutomationError(
            WindowsErrorCode.APPLICATION_NOT_REGISTERED,
            f"Application '{identifier}' is not registered in the approved catalog.",
            details={"application": identifier},
        )

    def register_custom_application(
        self,
        db: Session,
        payload: CustomApplicationCreate,
    ) -> ApplicationCatalogEntry:
        """Validate executable safety and persist a user-approved custom application."""
        resolved_exe = validate_executable_path(payload.executable_path, require_exists=True)
        existing = db.scalar(
            select(WindowsApplicationDefinition).where(
                WindowsApplicationDefinition.app_id == payload.app_id
            )
        )
        aliases = sorted({a.strip().lower() for a in payload.aliases if a.strip()})
        if existing is not None:
            existing.display_name = payload.display_name
            existing.executable_path = str(resolved_exe)
            existing.category = payload.category.strip().lower()
            existing.aliases = aliases
            existing.description = payload.description
            existing.enabled = True
            existing.updated_at = utc_now()
            row = existing
        else:
            row = WindowsApplicationDefinition(
                app_id=payload.app_id,
                display_name=payload.display_name,
                executable_path=str(resolved_exe),
                category=payload.category.strip().lower(),
                source_type="custom",
                aliases=aliases,
                description=payload.description,
                enabled=True,
            )
            db.add(row)
        db.commit()
        db.refresh(row)
        return self._load_custom_entries(db)[-1]

    def delete_custom_application(self, db: Session, app_id: str) -> None:
        row = db.scalar(
            select(WindowsApplicationDefinition).where(
                WindowsApplicationDefinition.app_id == app_id.strip().lower()
            )
        )
        if row is None:
            raise WindowsAutomationError(
                WindowsErrorCode.APPLICATION_NOT_FOUND,
                f"Custom application '{app_id}' was not found.",
                details={"app_id": app_id},
            )
        db.delete(row)
        db.commit()

    def build_refresh_response(
        self,
        db: Session | None = None,
        *,
        refresh: bool = True,
    ) -> CatalogRefreshResponse:
        entries = self.list_entries(db, refresh=refresh, include_running_status=True)
        public_items = [
            ApplicationCatalogResponse(
                app_id=e.app_id,
                display_name=e.display_name,
                source_type=e.source_type,
                category=e.category,
                executable_available=e.executable_available,
                executable_name=e.executable_name,
                is_running=e.is_running,
                running_pids=e.running_pids,
                aliases=e.aliases,
                description=e.description,
                enabled=e.enabled,
            )
            for e in entries
        ]
        return CatalogRefreshResponse(
            total=len(entries),
            builtin_count=sum(1 for e in entries if e.source_type == "builtin"),
            installed_count=sum(1 for e in entries if e.source_type == "installed"),
            shortcut_count=sum(1 for e in entries if e.source_type == "shortcut"),
            custom_count=sum(1 for e in entries if e.source_type == "custom"),
            refreshed_at=utc_now(),
            applications=public_items,
        )
