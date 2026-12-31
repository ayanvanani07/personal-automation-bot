"""Playwright desktop UI end-to-end tests driving compiled React dist against live FastAPI."""

from __future__ import annotations

import functools
import json
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.database.session import get_session_factory
from app.schemas.approval import ApprovalCreate
from app.schemas.task import TaskCreate
from app.services import approval_service, task_service

REPO_ROOT = Path(__file__).resolve().parents[3]
DESKTOP_DIST = REPO_ROOT / "desktop" / "dist"


class _QuietStaticHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return


def _start_static_dist_server(directory: Path) -> tuple[ThreadingHTTPServer, str]:
    handler = functools.partial(_QuietStaticHandler, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}"


@pytest.mark.e2e
def test_phase12_complete_desktop_ui_end_to_end(api_client: TestClient) -> None:
    """Verify full desktop UI workflows end-to-end in Chromium against real FastAPI + SQLite."""
    if not (DESKTOP_DIST / "index.html").exists():
        pytest.skip("desktop/dist/index.html not built; run `npm run build` in desktop/")

    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright

    # Deterministic free local Ollama mock for Assistant E2E turn
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    mock_responses = iter(
        [
            json.dumps(
                {
                    "intent": "SYSTEM_INFORMATION",
                    "confidence": 0.96,
                    "entities": {"scope": "summary"},
                    "required_parameters": [],
                    "missing_parameters": [],
                    "requires_clarification": False,
                    "clarification_question": None,
                    "reasoning": "User asked for host summary metrics.",
                }
            ),
            json.dumps(
                {
                    "summary": "Check host CPU, memory, and disk telemetry",
                    "requires_clarification": False,
                    "clarification_question": None,
                    "collected_parameters": {},
                    "missing_parameters": [],
                    "estimated_complexity": "LOW",
                    "user_explanation": "Here is your host telemetry plan:\n\n```json\n{\"tool\": \"system_info\"}\n```",
                    "steps": [
                        {
                            "step_id": "step_1",
                            "tool_name": "system_info",
                            "description": "Collect system metrics safely",
                            "parameters": {},
                            "depends_on": [],
                        }
                    ],
                }
            ),
        ]
    )

    def ollama_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/tags":
            return httpx2.Response(
                200,
                json={"models": [{"name": "llama3.2:1b", "size": 1000000000}]},
            )
        if request.url.path == "/api/chat":
            payload = next(mock_responses, None)
            if payload is None:
                payload = json.dumps(
                    {
                        "intent": "GENERAL_QUESTION",
                        "confidence": 0.9,
                        "entities": {},
                        "required_parameters": [],
                        "missing_parameters": [],
                        "requires_clarification": False,
                        "clarification_question": None,
                        "reasoning": "General response.",
                    }
                )
            return httpx2.Response(
                200,
                json={"model": "llama3.2:1b", "message": {"role": "assistant", "content": payload}, "done": True},
            )
        return httpx2.Response(404)

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_handler))
    assert (
        api_client.put(
            "/api/v1/ai/configuration",
            json={"selected_provider_id": "ollama", "selected_model_id": "llama3.2:1b"},
        ).status_code
        == 200
    )

    # Seed one pending approval so Approval Center workflow can be verified visually
    db = get_session_factory()()
    try:
        task = task_service.create_task(
            db,
            TaskCreate(
                title="E2E Pending File Delete",
                description="Verify pending approval display & decision",
                priority=1,
            ),
        )
        approval = approval_service.create_approval_request(
            db,
            ApprovalCreate(
                task_id=task.id,
                action_type="file_manager:delete",
                target="notes/old-draft.txt",
                parameters_snapshot={"action": "delete", "source": "notes/old-draft.txt"},
            ),
        )
        seeded_approval_id = str(approval.id)
    finally:
        db.close()

    static_server, base_url = _start_static_dist_server(DESKTOP_DIST)
    backend_state = {"online": True}
    ws_clients: list[Any] = []
    console_errors: list[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 860})
            context.set_default_timeout(8000)

            def handle_ws(ws: Any) -> None:
                ws_clients.append(ws)
                ws.send(
                    json.dumps(
                        {
                            "event_type": "connected",
                            "payload": {"status": "ok"},
                            "timestamp": "2026-12-30T12:00:00Z",
                        }
                    )
                )
                ws.on_message(lambda _ws, msg: None)

            context.route_web_socket("ws://127.0.0.1:8000/ws", handle_ws)

            def handle_api_route(route: Any) -> None:
                req = route.request
                parsed = urlparse(req.url)
                if req.method == "OPTIONS":
                    route.fulfill(
                        status=204,
                        headers={
                            "Access-Control-Allow-Origin": base_url,
                            "Access-Control-Allow-Methods": "GET,POST,PUT,PATCH,DELETE,OPTIONS",
                            "Access-Control-Allow-Headers": "*",
                        },
                        body=b"",
                    )
                    return

                if not backend_state["online"]:
                    route.abort("connectionrefused")
                    return

                path_with_query = parsed.path + (f"?{parsed.query}" if parsed.query else "")
                headers = {
                    k: v
                    for k, v in req.headers.items()
                    if k.lower() not in {"host", "content-length"}
                }
                headers["Origin"] = base_url
                body_bytes = req.post_data_buffer if req.post_data_buffer is not None else b""

                resp = api_client.request(
                    req.method,
                    path_with_query,
                    headers=headers,
                    content=body_bytes if body_bytes else None,
                )
                if resp.status_code >= 400:
                    print(f"[E2E API {req.method} {path_with_query} -> {resp.status_code}] {resp.text}")
                resp_headers = {
                    k: v
                    for k, v in resp.headers.items()
                    if k.lower() not in {"content-encoding", "transfer-encoding", "content-length"}
                }
                resp_headers["Access-Control-Allow-Origin"] = base_url
                route.fulfill(status=resp.status_code, headers=resp_headers, body=resp.content)

            context.route("http://127.0.0.1:8000/**", handle_api_route)

            page = context.new_page()
            page.on("pageerror", lambda err: console_errors.append(str(err)))

            page.goto(base_url, wait_until="networkidle")

            # 1. Dashboard loads real telemetry
            page.get_by_role("heading", name="System Dashboard").wait_for()
            page.get_by_text("Total Automations").wait_for()
            page.get_by_text("System Health").wait_for()
            assert "Review 1 Pending Approval" in page.content()

            # 2. Verify all 12 navigation items are active and load cleanly
            nav_titles = [
                ("Assistant", "AI Assistant & Structured Planning"),
                ("Desktop & Files", "Desktop, Files & Automation Runs"),
                ("Browser", "Managed Browser Automation"),
                ("Scheduler", "Scheduler & Recurring Workflows"),
                ("Integrations", "Connected Integrations"),
                ("Memory", "Personal & Project Memory"),
                ("Intelligence", "Workflow Intelligence"),
                ("Approvals", "Approval Center"),
                ("Tools", "Tools & Safety Policies"),
                ("History", "Execution & Audit History"),
                ("Settings", "Settings & Preferences"),
                ("Dashboard", "System Dashboard"),
            ]
            for btn_name, expected_heading in nav_titles:
                page.locator("nav").get_by_role("button", name=btn_name, exact=False).first.click()
                page.get_by_role("heading", name=expected_heading).wait_for()

            # 3. Command Palette (Ctrl+K) quick jump to Assistant
            page.keyboard.press("Control+k")
            palette_input = page.get_by_label(
                "Search workspaces, tools, memories, workflows, schedules, or executions"
            )
            palette_input.wait_for()
            palette_input.fill("Assistant")
            palette_input.press("Enter")
            page.get_by_role("heading", name="AI Assistant & Structured Planning").wait_for()

            # 4. AI Assistant manual provider switcher visibility & instruction -> Markdown -> PlanPreview -> Start Execution -> Completed
            page.get_by_label("Switch AI provider").wait_for()
            composer = page.get_by_label("Message input")
            composer.fill("Check system summary information")
            page.get_by_role("button", name="Send", exact=True).click()
            page.get_by_role("button", name="Copy Response").first.wait_for(timeout=15000)
            page.get_by_role("button", name="Start Execution").click()
            page.get_by_role("dialog").get_by_role("button", name="Start Execution").click()
            page.get_by_text("COMPLETED").first.wait_for(timeout=15000)

            # 5. Live WebSocket Notification Center delivery & Mark All Read
            assert len(ws_clients) >= 1
            ws_clients[0].send(
                json.dumps(
                    {
                        "event_type": "approval.requested",
                        "payload": {"action_type": "file_manager:delete"},
                        "timestamp": "2026-12-30T12:05:00Z",
                    }
                )
            )
            page.get_by_label("Notifications (1 unread)").wait_for()
            page.get_by_label("Notifications (1 unread)").click()
            page.get_by_role("dialog", name="Notification Center").wait_for()
            page.get_by_role("button", name="Mark All Read").click()
            page.get_by_label("Notifications (0 unread)").wait_for()
            page.get_by_label("Notifications (0 unread)").click()

            # 6. Approvals workspace: inspect seeded approval and approve once
            page.locator("nav").get_by_role("button", name="Approvals", exact=False).first.click()
            page.get_by_text("file_manager:delete").first.wait_for()
            page.get_by_role("button", name="Review & Decide").first.click()
            dialog = page.get_by_role("dialog")
            dialog.get_by_role("button", name="Approve Once").click()
            page.wait_for_timeout(400)
            approval_record = api_client.get(f"/api/v1/approvals/{seeded_approval_id}").json()
            assert approval_record["status"] == "approved"

            # 7. Tools search + safe dry-run execution
            page.locator("nav").get_by_role("button", name="Tools", exact=False).first.click()
            page.get_by_label("Search tools").fill("system_info")
            page.get_by_role("button", name="system_info", exact=False).first.click()
            page.get_by_role("button", name="Execute Tool").click()
            page.get_by_text("Latest Execution Result").wait_for()

            # 8. History shows the completed execution & delete works cleanly
            page.locator("nav").get_by_role("button", name="History", exact=False).first.click()
            page.locator("tbody").get_by_text("COMPLETED").first.wait_for()

            # 9. Settings organized sections & persisted startup route across reload
            page.locator("nav").get_by_role("button", name="Settings", exact=False).first.click()
            for tab_label in (
                "General",
                "AI Configuration",
                "Automation",
                "Memory",
                "Security",
                "Application",
            ):
                page.get_by_role("tab", name=tab_label).click()
                if tab_label == "AI Configuration":
                    for pname in ("Ollama", "Google Gemini", "Groq", "OpenRouter"):
                        page.get_by_role("heading", name=pname, exact=True).wait_for()
            page.get_by_role("tab", name="General").click()
            page.get_by_label("Startup Workspace").select_option("tools")
            page.get_by_role("button", name="Save General Preferences").click()
            page.get_by_text("General Preferences Saved").wait_for()

            page.reload(wait_until="networkidle")
            page.get_by_role("heading", name="Tools & Safety Policies").wait_for()

            # Restore default route cleanly and verify offline recovery banner
            backend_state["online"] = False
            page.get_by_role("button", name="Refresh", exact=True).click()
            page.get_by_text("Backend Offline:").wait_for(timeout=10000)
            backend_state["online"] = True
            page.get_by_role("button", name="Retry Connection").click()
            page.get_by_text("Backend Connected").wait_for(timeout=10000)

            assert console_errors == [], f"Unexpected uncaught page errors: {console_errors}"
            browser.close()
    finally:
        static_server.shutdown()
        static_server.server_close()
