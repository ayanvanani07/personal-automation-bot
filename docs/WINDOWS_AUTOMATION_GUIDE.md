# Windows Desktop & Advanced Filesystem Automation Guide (Phase 7)

Personal Automation Bot expands its capability set with a modular, Windows-first desktop automation architecture (`backend/app/tools/windows/`) and deterministic filesystem intelligence/organization tools (`backend/app/tools/filesystem/`). All capabilities execute exclusively through Phase 3 `ToolRegistry.execute_authorized()`, Phase 3.1 `PermissionManager`, and Phase 6 `AutomationEngine`.

---

## 1. Supported Platforms & Compatibility

- **Primary Runtime**: Windows 10 / Windows 11 (`sys.platform == "win32"`) using Python stdlib `ctypes` (`user32`, `kernel32`, `advapi32`), `winreg`, `psutil`, and a pure-Python `.lnk` target parser (`_lnk_parser.py`) with zero external native UI automation build bloat.
- **Cross-Platform Import Safety**: All Win32 calls are guarded under `sys.platform == "win32"` and abstract backend protocols so tests and imports run cleanly on Linux/macOS without crashing; invoking Windows-only tools on non-Windows hosts fails cleanly with `501 UNSUPPORTED_PLATFORM`.

---

## 2. Application Catalog & Safe Launching (`windows_apps`)

- **Discovery (`ApplicationCatalogService`)**: Performs bounded read-only scans of curated Windows applications (`notepad`, `calculator`, `paint`, `explorer`, `chrome`, `edge`, `firefox`, `vscode`), Windows Registry `App Paths`, and Start Menu `.lnk` shortcuts (depth `<= 3`, entry caps). Never recursively scans the full system drive.
- **Custom Applications**: Users can register or remove custom `.exe` paths through `POST /api/v1/windows/applications/custom` (`WindowsApplicationDefinition` table). Script/shell interpreters (`cmd.exe`, `powershell.exe`, `pwsh.exe`, `.bat`, `.ps1`, `.vbs`, LOLBins) and NTFS ADS paths are rejected.
- **No-Shell Launching (`ApplicationLauncherService`, `ExplorerManagerService`)**:
  - Launches only resolved catalog binaries via `subprocess.Popen([exe_path], shell=False)` with zero arbitrary CLI arguments or admin elevation.
  - `open_folder` and `open_document` strictly validate paths inside `Settings.resolved_allowed_filesystem_roots` (configured storage directories or explicitly added roots) and allow only safe non-executable document extensions.
  - `open_url` restricts scheme validation strictly to `http://` and `https://`.

---

## 3. Window Management & Identity Revalidation (`windows_windows`)

- **Enumerated Properties**: `hwnd`, `title`, `class_name`, `pid`, `process_name`, `state` (`normal|minimized|maximized`), `is_foreground`, `is_elevated`, `is_protected`, and pixel bounds.
- **Safety Boundaries**:
  - System shell windows (`Progman`, `Shell_TrayWnd`, `WorkerW`, `dwm.exe`, `csrss.exe`, `winlogon.exe`) and the host app/backend PIDs are marked protected.
  - Elevated UAC windows (`SECURITY_MANDATORY_HIGH_RID` checked via `OpenProcessToken` + `TokenIntegrityLevel`) are blocked.
  - Mutating window actions (`focus`, `minimize`, `maximize`, `restore`, `close`) require identity verification (`hwnd` + `expected_pid`/`expected_process_name`), failing with `WINDOW_IDENTITY_CHANGED` on reuse/mismatch.
  - **`close` sends polite `WM_CLOSE` (`PostMessageW`) and never terminates processes**, and is classified `HIGH` risk requiring user approval (`ApprovalDialog`).

---

## 4. Restricted Keyboard & Mouse Input (`windows_input`)

- **`enabled_by_default = False`** and **`default_risk = HIGH`** (approval required even after user enablement).
- Enforces active desktop session availability (`OpenInputDesktopW`), target window identity + non-elevated check, explicit key allowlist (`ALLOWED_KEYS`), safe shortcut allowlist (`ctrl+a|c|f|s|v|z`, `alt+tab` — never `ctrl+alt+del`/`win+r`), `MAX_TYPED_TEXT_LENGTH = 200`, and virtual-screen coordinate bounds checks (`INVALID_SCREEN_COORDINATES`).
- Never installs global hooks (`SetWindowsHookEx`) or captures passwords/keystrokes.

---

## 5. Advanced Filesystem Tools & Organization Workflow

- **`filesystem_inspector` (`LOW` risk, read-only)**:
  - `metadata`: Size, timestamps, MIME type, read-only flags, and category classification.
  - `stats`: Recursive counts (excluding protected segments), empty directories, extensions, and categories.
  - `disk_usage`: Workspace byte totals, partition capacity, and largest files.
  - `duplicates`: Exact byte-size bucketing followed by streaming SHA-256 verification.
  - `organize_plan`: Generates deterministic collision-safe move proposals without modifying files.
- **`filesystem_organizer` (`HIGH` risk, `enabled_by_default = False`)**:
  - Applies approved move plans with `collision_policy` in `{"rename", "skip", "fail"}` (`FILE_OPERATION_CONFLICT` when `"fail"` encounters an existing destination; **zero silent overwrites**).

---

## 6. Process & System Telemetry Controls

- `process_manager` supports `name_filter` listing and `expected_name` + `is_protected` verification before termination, blocking `pid <= 4`, backend/parent shell PIDs, and `PROTECTED_PROCESS_NAMES`.
- `system_info` & `resource_monitor` add CPU brand name (`ProcessorNameString`), OS version, uptime, battery sensor state, desktop session status, network adapter link states (no IP/MAC PII), and fixed disk partition usage.

---

## 7. Troubleshooting

- **`503 DESKTOP_SESSION_UNAVAILABLE`**: Windows workstation is locked, running inside a non-interactive service session, or desktop metrics are unavailable.
- **`403 TOOL_DISABLED` on `filesystem_organizer` or `windows_input`**: Enable the tool explicitly from the **Tools** view (`PATCH /api/v1/tools/{name}`) when ready to approve operations.
- **Folder access outside default `storage/`**: Add explicit safe directories (e.g., a test downloads folder) to `ALLOWED_FILESYSTEM_ROOTS` in `backend/.env` rather than disabling path confinement.
