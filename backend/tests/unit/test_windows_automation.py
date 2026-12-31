"""Unit & security tests for Phase 7 Windows desktop, filesystem intelligence, and process guards."""

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from app.core.constants import PolicyDecision, RiskLevel, ToolCategory, WindowsErrorCode
from app.core.exceptions import PermissionDeniedError
from app.security.permission_manager import PermissionManager
from app.security.policy_engine import PolicyEngine
from app.tools.base.tool_context import ToolContext
from app.tools.filesystem.filesystem_inspector import FilesystemInspectorTool
from app.tools.filesystem.filesystem_organizer import FilesystemOrganizerTool
from app.tools.system.process_manager import ProcessManagerTool
from app.tools.system.resource_monitor import ResourceMonitorTool
from app.tools.system.system_info import SystemInfoTool
from app.tools.windows.application_catalog import (
    ApplicationCatalogService,
    validate_executable_path,
)
from app.tools.windows.application_launcher import ApplicationLauncherService
from app.tools.windows.desktop_session import DesktopSessionService
from app.tools.windows.exceptions import WindowsAutomationError
from app.tools.windows.explorer_manager import ExplorerManagerService
from app.tools.windows.keyboard_controller import KeyboardControllerService
from app.tools.windows.mouse_controller import MouseControllerService
from app.tools.windows.process_inspector import (
    find_matching_processes,
    verify_process_identity_for_termination,
)
from app.tools.windows.schemas import (
    ApplicationCatalogEntry,
    CustomApplicationCreate,
    VirtualScreenBounds,
    WindowInfo,
)
from app.tools.windows.window_inspector import WindowInspectorService
from app.tools.windows.window_manager import WindowManagerService
from app.tools.windows.windows_tools import (
    WindowsInputControllerTool,
    WindowsWindowManagerTool,
)


class _MockCatalogBackend:
    def __init__(self, entries: list[ApplicationCatalogEntry], *, windows: bool = True) -> None:
        self._entries = entries
        self._windows = windows

    def is_windows(self) -> bool:
        return self._windows

    def discover_entries(self) -> list[ApplicationCatalogEntry]:
        return list(self._entries)


class _MockSessionProbe:
    def __init__(self, *, platform: str = "win32", open_desktop: bool = True) -> None:
        self._platform = platform
        self._open = open_desktop

    def get_platform(self) -> str:
        return self._platform

    def is_interactive_desktop_open(self) -> bool:
        return self._open

    def get_virtual_screen_bounds(self) -> VirtualScreenBounds | None:
        return VirtualScreenBounds(left=0, top=0, width=1920, height=1080)


class _MockWindowBackend:
    def __init__(self, windows: list[WindowInfo], *, windows_os: bool = True) -> None:
        self._windows = windows
        self._windows_os = windows_os
        self.actions_called: list[tuple[str, int]] = []

    def is_windows(self) -> bool:
        return self._windows_os

    def list_windows(self) -> list[WindowInfo]:
        return list(self._windows)

    def get_foreground_hwnd(self) -> int | None:
        for w in self._windows:
            if w.is_foreground:
                return w.hwnd
        return None

    def focus_window(self, hwnd: int) -> bool:
        self.actions_called.append(("focus", hwnd))
        return True

    def minimize_window(self, hwnd: int) -> bool:
        self.actions_called.append(("minimize", hwnd))
        return True

    def maximize_window(self, hwnd: int) -> bool:
        self.actions_called.append(("maximize", hwnd))
        return True

    def restore_window(self, hwnd: int) -> bool:
        self.actions_called.append(("restore", hwnd))
        return True

    def close_window(self, hwnd: int) -> bool:
        self.actions_called.append(("close", hwnd))
        return True


class _MockInputBackend:
    def __init__(self) -> None:
        self.events: list[tuple] = []

    def send_unicode_text(self, text: str) -> None:
        self.events.append(("text", text))

    def send_key(self, vk_code: int) -> None:
        self.events.append(("key", vk_code))

    def send_shortcut(self, vk_codes: tuple[int, ...]) -> None:
        self.events.append(("shortcut", vk_codes))

    def move(self, x: int, y: int) -> None:
        self.events.append(("move", x, y))

    def click(self, x: int, y: int, *, button: str = "left") -> None:
        self.events.append(("click", x, y, button))

    def scroll(self, delta: int) -> None:
        self.events.append(("scroll", delta))


@pytest.mark.unit
def test_application_catalog_validation_custom_registration_and_launcher(
    db_session,
    tmp_path: Path,
) -> None:
    fake_exe = tmp_path / "demo_editor.exe"
    fake_exe.write_bytes(b"MZ")
    missing_exe = tmp_path / "missing_app.exe"

    # Reject script/shell interpreters and ADS tricks
    for dangerous in (
        r"C:\Windows\System32\cmd.exe",
        r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
        str(tmp_path / "script.bat"),
        str(tmp_path / "app.exe:stream"),
    ):
        with pytest.raises(WindowsAutomationError):
            validate_executable_path(dangerous)

    backend = _MockCatalogBackend(
        [
            ApplicationCatalogEntry(
                app_id="demo_editor",
                display_name="Demo Editor",
                source_type="builtin",
                category="utility",
                executable_available=True,
                executable_path=str(fake_exe),
                executable_name=fake_exe.name,
                aliases=["editor"],
            ),
            ApplicationCatalogEntry(
                app_id="broken_app",
                display_name="Broken App",
                source_type="installed",
                executable_available=False,
                executable_path=str(missing_exe),
                executable_name=missing_exe.name,
            ),
        ]
    )
    catalog = ApplicationCatalogService(backend=backend)
    summary = catalog.build_refresh_response(db_session, refresh=True)
    assert summary.total == 2
    assert summary.builtin_count == 1
    assert summary.installed_count == 1

    # Register and delete a custom exe app cleanly
    custom = catalog.register_custom_application(
        db_session,
        CustomApplicationCreate(
            app_id="custom_tool",
            display_name="Custom Tool",
            executable_path=str(fake_exe),
            aliases=["ctool"],
        ),
    )
    assert custom.source_type == "custom"
    assert catalog.resolve_application("ctool", db=db_session).app_id == "custom_tool"
    catalog.delete_custom_application(db_session, "custom_tool")

    # Launcher passes single validated path with zero arbitrary CLI flags
    launched_argvs: list[list[str]] = []

    def mock_runner(argv: list[str]) -> int:
        launched_argvs.append(argv)
        return 4242

    launcher = ApplicationLauncherService(
        catalog=catalog,
        process_launcher=mock_runner,
        platform_name="win32",
    )
    res = launcher.launch_application("editor", db=db_session)
    assert res.launched is True
    assert res.pid == 4242
    assert launched_argvs == [[str(fake_exe.resolve())]]

    # Missing exe fails deterministically
    with pytest.raises(WindowsAutomationError) as miss_err:
        launcher.launch_application("broken_app", db=db_session)
    assert miss_err.value.windows_error_code == WindowsErrorCode.EXECUTABLE_NOT_FOUND

    # Unregistered application fails deterministically
    with pytest.raises(WindowsAutomationError) as unreg_err:
        launcher.launch_application("evil_unknown_bin", db=db_session)
    assert unreg_err.value.windows_error_code == WindowsErrorCode.APPLICATION_NOT_REGISTERED

    # Launch failure normalized
    failing_launcher = ApplicationLauncherService(
        catalog=catalog,
        process_launcher=lambda _argv: (_ for _ in ()).throw(OSError("Access denied")),
        platform_name="win32",
    )
    with pytest.raises(WindowsAutomationError) as fail_err:
        failing_launcher.launch_application("demo_editor", db=db_session)
    assert fail_err.value.windows_error_code == WindowsErrorCode.APPLICATION_LAUNCH_FAILED

    # Unsupported platform degrades cleanly
    linux_launcher = ApplicationLauncherService(
        catalog=catalog,
        process_launcher=mock_runner,
        platform_name="linux",
    )
    with pytest.raises(WindowsAutomationError) as plat_err:
        linux_launcher.launch_application("demo_editor", db=db_session)
    assert plat_err.value.windows_error_code == WindowsErrorCode.UNSUPPORTED_PLATFORM


@pytest.mark.unit
def test_explorer_manager_confinement_documents_and_urls(tmp_path: Path) -> None:
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    note = docs_dir / "notes.txt"
    note.write_text("hello", encoding="utf-8")
    script = docs_dir / "payload.bat"
    script.write_text("echo bad", encoding="utf-8")

    opened_folders: list[list[str]] = []
    opened_docs: list[str] = []
    opened_urls: list[str] = []

    explorer = ExplorerManagerService(
        explorer_runner=lambda argv: opened_folders.append(argv) or 111,
        shell_opener=lambda p: opened_docs.append(p),
        url_opener=lambda u: opened_urls.append(u) or True,
        platform_name="win32",
    )

    folder_res = explorer.open_folder("docs", (tmp_path,))
    assert folder_res["opened"] is True
    assert opened_folders == [["explorer.exe", str(docs_dir.resolve())]]

    doc_res = explorer.open_document("docs/notes.txt", (tmp_path,))
    assert doc_res["opened"] is True
    assert opened_docs == [str(note.resolve())]

    with pytest.raises(WindowsAutomationError) as bad_doc:
        explorer.open_document("docs/payload.bat", (tmp_path,))
    assert bad_doc.value.windows_error_code == WindowsErrorCode.FILESYSTEM_ACCESS_DENIED

    with pytest.raises(WindowsAutomationError):
        explorer.open_folder("../../Windows", (tmp_path,))

    assert explorer.open_url("https://example.org")["opened"] is True
    with pytest.raises(WindowsAutomationError):
        explorer.open_url("javascript:alert(1)")


@pytest.mark.unit
def test_window_manager_identity_verification_protection_and_input_controls(tmp_path: Path) -> None:
    sess = DesktopSessionService(probe=_MockSessionProbe(platform="win32", open_desktop=True))
    win_notepad = WindowInfo(
        hwnd=101,
        title="Untitled - Notepad",
        class_name="Notepad",
        pid=5001,
        process_name="notepad.exe",
        state="normal",
        is_foreground=True,
        is_elevated=False,
        is_protected=False,
    )
    win_admin = WindowInfo(
        hwnd=202,
        title="Administrator Prompt",
        class_name="ConsoleWindowClass",
        pid=6002,
        process_name="elevated_tool.exe",
        state="normal",
        is_foreground=False,
        is_elevated=True,
        is_protected=False,
    )
    win_shell = WindowInfo(
        hwnd=303,
        title="Program Manager",
        class_name="Progman",
        pid=900,
        process_name="explorer.exe",
        state="normal",
        is_foreground=False,
        is_elevated=False,
        is_protected=True,
    )

    backend = _MockWindowBackend([win_notepad, win_admin, win_shell])
    inspector = WindowInspectorService(backend=backend)
    mgr = WindowManagerService(inspector=inspector, session_service=sess)

    listed = inspector.list_windows()
    assert [w.hwnd for w in listed] == [101, 202]  # Shell Progman filtered from normal view
    assert inspector.get_foreground_window().hwnd == 101

    assert mgr.perform_action("focus", hwnd=101, expected_pid=5001)["dry_run"] is False
    assert mgr.perform_action("minimize", hwnd=101, expected_pid=5001)["action"] == "minimize"
    assert mgr.perform_action("maximize", hwnd=101, expected_pid=5001)["action"] == "maximize"
    assert mgr.perform_action("restore", hwnd=101, expected_pid=5001)["action"] == "restore"
    assert mgr.perform_action("close", hwnd=101, expected_pid=5001)["action"] == "close"
    assert ("close", 101) in backend.actions_called

    # Window identity change rejected cleanly
    with pytest.raises(WindowsAutomationError) as id_err:
        mgr.perform_action("focus", hwnd=101, expected_pid=9999)
    assert id_err.value.windows_error_code == WindowsErrorCode.WINDOW_IDENTITY_CHANGED

    # Elevated UAC window and protected shell window blocked
    with pytest.raises(WindowsAutomationError) as uac_err:
        mgr.perform_action("focus", hwnd=202)
    assert uac_err.value.windows_error_code == WindowsErrorCode.PROTECTED_PROCESS

    with pytest.raises(WindowsAutomationError) as shell_err:
        mgr.perform_action("close", hwnd=303)
    assert shell_err.value.windows_error_code == WindowsErrorCode.PROTECTED_PROCESS

    # Window close policy classification requires HIGH risk approval
    perm_mgr = PermissionManager(policy_engine=PolicyEngine(require_approval_for_high_risk=True))
    win_tool = WindowsWindowManagerTool(inspector=inspector, manager=mgr)
    close_check = perm_mgr.check_tool_execution(
        db=None,
        tool_name=win_tool.definition.name,
        tool_enabled=True,
        category=win_tool.definition.category,
        default_risk=win_tool.definition.default_risk,
        parameters={"action": "close", "hwnd": 101},
        target="window:101",
        allowed_roots=(tmp_path,),
        dry_run=True,
    )
    assert close_check.requires_approval is True
    assert close_check.evaluation.decision == PolicyDecision.REQUIRE_APPROVAL

    # Controlled keyboard and mouse validation
    mock_input = _MockInputBackend()
    kbd = KeyboardControllerService(window_manager=mgr, session_service=sess, backend=mock_input)
    mouse = MouseControllerService(window_manager=mgr, session_service=sess, backend=mock_input)

    assert kbd.type_text(hwnd=101, text="Hello", expected_pid=5001)["char_count"] == 5
    assert kbd.press_key(hwnd=101, key="enter")["key"] == "enter"
    assert kbd.execute_shortcut(hwnd=101, shortcut="ctrl+s")["shortcut"] == "ctrl+s"
    assert mouse.click(hwnd=101, x=200, y=300)["button"] == "left"

    with pytest.raises(WindowsAutomationError) as bad_coord:
        mouse.click(hwnd=101, x=5000, y=300)
    assert bad_coord.value.windows_error_code == WindowsErrorCode.INVALID_SCREEN_COORDINATES

    with pytest.raises(WindowsAutomationError):
        kbd.execute_shortcut(hwnd=101, shortcut="ctrl+alt+del")

    # Locked/unavailable desktop session blocks actions
    locked_sess = DesktopSessionService(probe=_MockSessionProbe(platform="win32", open_desktop=False))
    locked_mgr = WindowManagerService(inspector=inspector, session_service=locked_sess)
    with pytest.raises(WindowsAutomationError) as sess_err:
        locked_mgr.perform_action("focus", hwnd=101)
    assert sess_err.value.windows_error_code == WindowsErrorCode.DESKTOP_SESSION_UNAVAILABLE


@pytest.mark.unit
def test_filesystem_inspector_organizer_and_protected_path_enforcement(tmp_path: Path) -> None:
    inbox = tmp_path / "downloads"
    inbox.mkdir()
    (inbox / "empty_sub").mkdir()
    (inbox / "report.pdf").write_bytes(b"%PDF-1.4 sample")
    (inbox / "dup_a.txt").write_text("identical-payload", encoding="utf-8")
    (inbox / "dup_b.txt").write_text("identical-payload", encoding="utf-8")
    # Pre-create destination collision inside Docs folder
    (inbox / "Documents").mkdir()
    (inbox / "Documents" / "report.pdf").write_bytes(b"existing")

    ctx = ToolContext(allowed_roots=(tmp_path,))
    inspector = FilesystemInspectorTool()
    organizer = FilesystemOrganizerTool()

    meta = inspector.execute(inspector.validate_parameters({"action": "metadata", "path": "downloads/report.pdf"}), ctx)
    assert meta.data["category"] == "Documents"
    assert meta.data["extension"] == ".pdf"

    stats = inspector.execute(inspector.validate_parameters({"action": "stats", "path": "downloads"}), ctx)
    assert stats.data["file_count"] == 4
    assert stats.data["empty_directory_count"] == 1

    disk = inspector.execute(inspector.validate_parameters({"action": "disk_usage", "path": "downloads"}), ctx)
    assert disk.data["scanned_bytes"] > 0

    dups = inspector.execute(inspector.validate_parameters({"action": "duplicates", "path": "downloads"}), ctx)
    assert dups.data["duplicate_group_count"] == 1

    plan = inspector.execute(inspector.validate_parameters({"action": "organize_plan", "path": "downloads"}), ctx)
    pdf_moves = [m for m in plan.data["proposed_moves"] if m["filename"] == "report.pdf"]
    assert len(pdf_moves) == 1
    assert pdf_moves[0]["collision_safe_renamed"] is True
    assert "report (1).pdf" in pdf_moves[0]["destination"]

    # Organizer with collision_policy="fail" never overwrites existing target
    with pytest.raises(WindowsAutomationError) as conflict_err:
        organizer.execute(
            organizer.validate_parameters(
                {
                    "directory": "downloads",
                    "collision_policy": "fail",
                    "operations": [
                        {
                            "source": "downloads/report.pdf",
                            "destination": "downloads/Documents/report.pdf",
                        }
                    ],
                }
            ),
            ctx,
        )
    assert conflict_err.value.windows_error_code == WindowsErrorCode.FILE_OPERATION_CONFLICT

    # Collision-safe rename moves files cleanly without touching existing target
    org_res = organizer.execute(
        organizer.validate_parameters(
            {
                "directory": "downloads",
                "collision_policy": "rename",
                "operations": [
                    {
                        "source": "downloads/report.pdf",
                        "destination": "downloads/Documents/report.pdf",
                    },
                    {
                        "source": "downloads/dup_a.txt",
                        "destination": "downloads/Documents/dup_a.txt",
                    },
                ],
            }
        ),
        ctx,
    )
    assert org_res.data["moved_count"] == 2
    assert (inbox / "Documents" / "report.pdf").read_bytes() == b"existing"
    assert (inbox / "Documents" / "report (1).pdf").read_bytes() == b"%PDF-1.4 sample"

    # PolicyEngine blocks protected paths inside batch organizer operations
    policy = PolicyEngine(require_approval_for_high_risk=True)
    perm_mgr = PermissionManager(policy_engine=policy)
    bad_ops_check = perm_mgr.check_tool_execution(
        db=None,
        tool_name=organizer.definition.name,
        tool_enabled=True,
        category=ToolCategory.FILESYSTEM,
        default_risk=RiskLevel.HIGH,
        parameters={
            "directory": "downloads",
            "operations": [{"source": "downloads/dup_b.txt", "destination": ".env"}],
        },
        target="downloads",
        allowed_roots=(tmp_path,),
        dry_run=True,
    )
    assert bad_ops_check.allowed is False
    assert bad_ops_check.evaluation.decision == PolicyDecision.DENY


@pytest.mark.unit
def test_expanded_system_tools_process_guards_and_no_shell_security(tmp_path: Path) -> None:
    ctx = ToolContext(allowed_roots=(tmp_path,))
    sys_res = SystemInfoTool().execute({}, ctx)
    assert "cpu_model" in sys_res.data
    assert "uptime_seconds" in sys_res.data
    assert "desktop_session_available" in sys_res.data

    res_out = ResourceMonitorTool().execute({}, ctx)
    assert isinstance(res_out.data["disk_partitions"], list)

    proc_tool = ProcessManagerTool()
    filtered = proc_tool.execute(
        proc_tool.validate_parameters({"action": "list", "name_filter": "python", "limit": 10}),
        ctx,
    )
    assert filtered.success is True

    # Current PID and critical OS process cannot be terminated
    with pytest.raises(WindowsAutomationError) as cur_err:
        verify_process_identity_for_termination(os.getpid())
    assert cur_err.value.windows_error_code == WindowsErrorCode.PROTECTED_PROCESS

    with patch("psutil.Process") as mock_proc_cls:
        mock_proc_cls.return_value.pid = 99991
        mock_proc_cls.return_value.name.return_value = "csrss.exe"
        with pytest.raises(WindowsAutomationError) as prot_err:
            verify_process_identity_for_termination(99991)
        assert prot_err.value.windows_error_code == WindowsErrorCode.PROTECTED_PROCESS

    # Input controller cannot execute without valid sealed ExecutionAuthorization
    with pytest.raises(PermissionDeniedError):
        WindowsInputControllerTool()
        from app.tools.registry import ToolRegistry

        reg = ToolRegistry()
        inp = WindowsInputControllerTool()
        reg.execute_authorized(inp, authorization="forged-token", context=ctx)  # type: ignore[arg-type]

    # Verify via Python AST that zero call sites pass shell=True or use keylogger hooks
    import ast

    tools_root = Path(__file__).resolve().parents[2] / "app" / "tools"
    for py_file in tools_root.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        tree = ast.parse(content, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        raise AssertionError(f"shell=True call detected in {py_file}")
        assert "SetWindowsHookEx" not in content
        assert "GetAsyncKeyState" not in content


@pytest.mark.unit
def test_find_matching_processes_hoists_protected_host_lookup() -> None:
    """Verify host parent-tree lookup runs at most once per scan regardless of process count."""

    class _FakeProc:
        def __init__(self, pid: int, name: str, mem: float) -> None:
            self.info = {
                "pid": pid,
                "name": name,
                "status": "running",
                "memory_percent": mem,
                "exe": f"C:\\Tools\\{name}",
            }

    fake_procs = [_FakeProc(1000 + idx, f"worker{idx}.exe", float(idx)) for idx in range(5)]

    with (
        patch("app.tools.windows.process_inspector.psutil.process_iter", return_value=fake_procs),
        patch(
            "app.tools.windows.process_inspector.get_protected_host_pids",
            return_value={0, 4, 99999},
        ) as host_lookup,
    ):
        detailed = find_matching_processes(limit=10)
        assert len(detailed) == 5
        assert host_lookup.call_count == 1

        host_lookup.reset_mock()
        fast = find_matching_processes(executable_names=("worker1.exe",), include_details=False)
        assert len(fast) == 1
        assert fast[0]["name"] == "worker1.exe"
        assert host_lookup.call_count == 0
