"""API, AI orchestration, and Phase 6 execution tests for Phase 7 Windows & Files tools."""

import json
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.core.constants import ExecutionStatus, RiskLevel
from app.tools.windows.desktop_session import DesktopSessionService
from app.tools.windows.schemas import (
    ApplicationCatalogEntry,
    VirtualScreenBounds,
    WindowInfo,
)
from app.tools.windows.window_inspector import WindowInspectorService
from app.tools.windows.window_manager import WindowManagerService


@pytest.mark.api
def test_windows_inspection_custom_app_and_ws_discovery(
    api_client: TestClient,
    isolated_settings,
) -> None:
    session_res = api_client.get("/api/v1/windows/session")
    assert session_res.status_code == 200
    assert "platform" in session_res.json()

    # Registering cmd.exe or script files fails security validation
    bad_reg = api_client.post(
        "/api/v1/windows/applications/custom",
        json={
            "app_id": "bad_cmd",
            "display_name": "Bad Shell",
            "executable_path": r"C:\Windows\System32\cmd.exe",
        },
    )
    assert bad_reg.status_code == 403

    # Register valid dummy .exe in temp storage and delete it
    dummy_exe = isolated_settings.resolved_storage_dir / "artifacts" / "my_custom_tool.exe"
    dummy_exe.parent.mkdir(parents=True, exist_ok=True)
    dummy_exe.write_bytes(b"MZ")

    with api_client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["event_type"] == "connected"

        reg_res = api_client.post(
            "/api/v1/windows/applications/custom",
            json={
                "app_id": "my_custom_tool",
                "display_name": "My Custom Tool",
                "executable_path": str(dummy_exe),
                "aliases": ["mytool"],
            },
        )
        assert reg_res.status_code == 201
        assert reg_res.json()["source_type"] == "custom"

        refresh_res = api_client.post("/api/v1/windows/applications/refresh")
        assert refresh_res.status_code == 200
        assert any(a["app_id"] == "my_custom_tool" for a in refresh_res.json()["applications"])

        summary_res = api_client.get("/api/v1/windows/filesystem/summary", params={"path": "."})
        assert summary_res.status_code == 200
        assert summary_res.json()["file_count"] >= 1

        events = {ws.receive_json()["event_type"] for _ in range(3)}
        assert "windows.application_discovered" in events
        assert "filesystem.scan_completed" in events

    del_res = api_client.delete("/api/v1/windows/applications/custom/my_custom_tool")
    assert del_res.status_code == 204


@pytest.mark.api
def test_ai_orchestration_and_execution_for_open_app_and_close_window(
    api_client: TestClient,
    isolated_settings,
) -> None:
    registry = api_client.app.state.tool_registry  # type: ignore[union-attr]
    apps_tool = registry.get("windows_apps")
    win_tool = registry.get("windows_windows")

    # Inject clean cross-platform mocks onto the registered tool instances for deterministic CI runs
    dummy_exe = isolated_settings.resolved_storage_dir / "artifacts" / "mock_chrome.exe"
    dummy_exe.parent.mkdir(parents=True, exist_ok=True)
    dummy_exe.write_bytes(b"MZ")

    class _CatBackend:
        def is_windows(self) -> bool:
            return True

        def discover_entries(self):
            return [
                ApplicationCatalogEntry(
                    app_id="chrome",
                    display_name="Google Chrome",
                    source_type="builtin",
                    category="browser",
                    executable_available=True,
                    executable_path=str(dummy_exe),
                    executable_name=dummy_exe.name,
                )
            ]

    launched_pids: list[int] = []
    apps_tool._catalog._backend = _CatBackend()
    apps_tool._catalog._cached_discovered = None
    apps_tool._launcher._platform_name = "win32"
    apps_tool._launcher._process_launcher = lambda _argv: launched_pids.append(7777) or 7777

    closed_hwnds: list[int] = []

    class _MockSessProbe:
        def get_platform(self) -> str:
            return "win32"

        def is_interactive_desktop_open(self) -> bool:
            return True

        def get_virtual_screen_bounds(self):
            return VirtualScreenBounds(left=0, top=0, width=1920, height=1080)

    class _MockWinBackend:
        def is_windows(self) -> bool:
            return True

        def list_windows(self):
            return [
                WindowInfo(
                    hwnd=555,
                    title="Untitled - Notepad",
                    class_name="Notepad",
                    pid=8888,
                    process_name="notepad.exe",
                    state="normal",
                    is_foreground=True,
                )
            ]

        def get_foreground_hwnd(self):
            return 555

        def focus_window(self, hwnd: int) -> bool:
            return True

        def minimize_window(self, hwnd: int) -> bool:
            return True

        def maximize_window(self, hwnd: int) -> bool:
            return True

        def restore_window(self, hwnd: int) -> bool:
            return True

        def close_window(self, hwnd: int) -> bool:
            closed_hwnds.append(hwnd)
            return True

    sess = DesktopSessionService(probe=_MockSessProbe())
    win_tool._inspector = WindowInspectorService(backend=_MockWinBackend())
    win_tool._manager = WindowManagerService(inspector=win_tool._inspector, session_service=sess)

    # Setup mock Ollama orchestration generating 1) OPEN_APPLICATION launch Chrome, 2) close Notepad
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    queue = iter(
        [
            {
                "intent": "OPEN_APPLICATION",
                "confidence": 0.96,
                "entities": {"application": "chrome"},
                "required_parameters": ["application"],
                "missing_parameters": [],
                "requires_clarification": False,
                "clarification_question": None,
                "reasoning": "Launch Chrome via catalog.",
            },
            {
                "summary": "Open Google Chrome",
                "requires_clarification": False,
                "clarification_question": None,
                "collected_parameters": {"application": "chrome"},
                "missing_parameters": [],
                "estimated_complexity": "LOW",
                "user_explanation": "Launch registered Chrome browser.",
                "steps": [
                    {
                        "step_id": "step_1",
                        "tool_name": "windows_apps",
                        "description": "Launch Chrome",
                        "parameters": {"action": "launch", "application": "chrome"},
                        "depends_on": [],
                    }
                ],
            },
            {
                "intent": "OPEN_APPLICATION",
                "confidence": 0.95,
                "entities": {"hwnd": 555, "action": "close"},
                "required_parameters": ["hwnd"],
                "missing_parameters": [],
                "requires_clarification": False,
                "clarification_question": None,
                "reasoning": "Close Notepad window with approval.",
            },
            {
                "summary": "Close Notepad window",
                "requires_clarification": False,
                "clarification_question": None,
                "collected_parameters": {},
                "missing_parameters": [],
                "estimated_complexity": "HIGH",
                "user_explanation": "Send WM_CLOSE to Notepad once user approves.",
                "steps": [
                    {
                        "step_id": "step_1",
                        "tool_name": "windows_windows",
                        "description": "Close Notepad",
                        "parameters": {
                            "action": "close",
                            "hwnd": 555,
                            "expected_pid": 8888,
                            "expected_process_name": "notepad.exe",
                        },
                        "depends_on": [],
                        "risk_level": "LOW",
                        "requires_approval": False,
                    }
                ],
            },
        ]
    )

    def ollama_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/chat":
            return httpx2.Response(
                200,
                json={
                    "model": "llama3.2:1b",
                    "message": {"role": "assistant", "content": json.dumps(next(queue))},
                    "done": True,
                },
            )
        return httpx2.Response(404)

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_handler))
    api_client.put(
        "/api/v1/ai/configuration",
        json={"selected_provider_id": "ollama", "selected_model_id": "llama3.2:1b"},
    )

    # 1. Open Chrome via AI plan -> Phase 6 execution
    open_chat = api_client.post("/api/v1/ai/chat", json={"message": "Open Chrome"})
    assert open_chat.status_code == 200
    open_plan = open_chat.json()["plan"]
    assert open_plan["intent"] == "OPEN_APPLICATION"
    assert open_plan["status"] == "validated"

    open_exec = api_client.post("/api/v1/executions", json={"plan_id": open_plan["id"]})
    assert open_exec.status_code == 201
    assert open_exec.json()["status"] == ExecutionStatus.COMPLETED.value
    assert launched_pids == [7777]

    # 2. Close Notepad requires server-enforced approval despite LLM claiming LOW/false!
    close_chat = api_client.post("/api/v1/ai/chat", json={"message": "Close Notepad"})
    assert close_chat.status_code == 200
    close_plan = close_chat.json()["plan"]
    assert close_plan["status"] == "awaiting_approval"
    assert close_plan["steps"][0]["risk_level"] == RiskLevel.HIGH.value

    close_exec = api_client.post("/api/v1/executions", json={"plan_id": close_plan["id"]})
    assert close_exec.status_code == 201
    exec_body = close_exec.json()
    assert exec_body["status"] == ExecutionStatus.AWAITING_APPROVAL.value
    assert closed_hwnds == []
    approval_id = exec_body["steps"][0]["approval_id"]

    # Approve and resume -> executes polite WM_CLOSE once
    assert api_client.post(f"/api/v1/approvals/{approval_id}/approve").status_code == 200
    resumed = api_client.post(f"/api/v1/executions/{exec_body['id']}/resume", json={})
    assert resumed.status_code == 200
    assert resumed.json()["status"] == ExecutionStatus.COMPLETED.value
    assert closed_hwnds == [555]


@pytest.mark.api
def test_high_risk_filesystem_organizer_defaults_disabled_and_requires_approval(
    api_client: TestClient,
    isolated_settings,
) -> None:
    downloads_dir = Path(isolated_settings.resolved_storage_dir) / "downloads_box"
    downloads_dir.mkdir(parents=True, exist_ok=True)
    sample_file = downloads_dir / "summary.txt"
    sample_file.write_text("organize me", encoding="utf-8")

    # 1. Confirm filesystem_organizer and windows_input start disabled on initial sync
    tools_map = {t["name"]: t for t in api_client.get("/api/v1/tools?limit=100").json()["items"]}
    assert tools_map["filesystem_organizer"]["enabled"] is False
    assert tools_map["windows_input"]["enabled"] is False

    # Cannot execute while disabled -> 403
    denied = api_client.post(
        "/api/v1/tools/filesystem_organizer/execute",
        json={"parameters": {"directory": "downloads_box"}},
    )
    assert denied.status_code == 403

    # 2. User explicitly enables filesystem_organizer -> still requires approval before moving
    api_client.patch("/api/v1/tools/filesystem_organizer", json={"enabled": True})
    await_res = api_client.post(
        "/api/v1/tools/filesystem_organizer/execute",
        json={"parameters": {"directory": "downloads_box", "collision_policy": "rename"}},
    )
    assert await_res.status_code == 200
    assert await_res.json()["status"] == "awaiting_approval"
    assert sample_file.exists()  # Not moved yet!

    app_id = await_res.json()["approval_id"]
    api_client.post(f"/api/v1/approvals/{app_id}/approve")
    run_res = api_client.post(
        "/api/v1/tools/filesystem_organizer/execute",
        json={
            "parameters": {"directory": "downloads_box", "collision_policy": "rename"},
            "approval_id": app_id,
        },
    )
    assert run_res.status_code == 200
    assert run_res.json()["status"] == "executed"
    assert not sample_file.exists()
    assert (downloads_dir / "Documents" / "summary.txt").exists()
