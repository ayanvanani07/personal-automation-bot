"""Phase 12.5 Playwright UX, motion, accessibility, reduced-motion, and multi-viewport quality tests."""

from __future__ import annotations

import functools
import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.core.constants import (
    AIPlanStatus,
    ExecutionStatus,
    OrchestrationIntent,
    PlanComplexity,
)
from app.database.session import get_session_factory
from app.models.ai_plan import AIPlan
from app.models.automation_execution import AutomationExecution
from app.models.task import Task
from app.schemas.conversation import ConversationCreate, MessageCreate
from app.services import conversation_service

REPO_ROOT = Path(__file__).resolve().parents[3]
DESKTOP_DIST = REPO_ROOT / "desktop" / "dist"


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return


def _start_dist_server(directory: Path) -> tuple[ThreadingHTTPServer, str]:
    handler = functools.partial(_QuietHandler, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}"


@pytest.mark.e2e
def test_phase12_5_responsive_viewports_motion_and_accessibility(api_client: TestClient) -> None:
    """Verify multi-viewport responsiveness, rail collapse, focus trap, reduced-motion, and scroll stability."""
    if not (DESKTOP_DIST / "index.html").exists():
        pytest.skip("desktop/dist/index.html not built; run `npm run build` in desktop/")

    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright

    # Seed realistic conversation + 14 messages + execution so Assistant scrolling and tables render data
    db = get_session_factory()()
    try:
        conv = conversation_service.create_conversation(
            db, ConversationCreate(title="Long Scroll & UX Thread")
        )
        for idx in range(12):
            role = "user" if idx % 2 == 0 else "assistant"
            conversation_service.add_message(
                db,
                conv.id,
                MessageCreate(
                    role=role,
                    content=f"Message #{idx + 1}: Checking workspace responsiveness, scrolling ergonomics, and table alignment across desktop breakpoints.",
                ),
            )

        plan = AIPlan(
            conversation_id=conv.id,
            intent=OrchestrationIntent.SYSTEM_INFORMATION.value,
            confidence=0.95,
            user_request="Check telemetry",
            summary="Inspect host metrics",
            user_explanation="Safe telemetry inspect.",
            status=AIPlanStatus.VALIDATED.value,
            estimated_complexity=PlanComplexity.LOW.value,
            is_validated=True,
        )
        db.add(plan)
        task = Task(
            conversation_id=conv.id,
            title="Telemetry Run",
            description="Sample completed execution",
            status="completed",
            priority=1,
        )
        db.add(task)
        db.flush()
        db.add(
            AutomationExecution(
                plan_id=plan.id,
                conversation_id=conv.id,
                task_id=task.id,
                status=ExecutionStatus.COMPLETED.value,
                total_steps=1,
                completed_steps=1,
                failed_steps=0,
                skipped_steps=0,
            )
        )
        db.commit()
    finally:
        db.close()

    # Keep Ollama mock responsive if Settings/Dashboard queries configuration
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    factory.set_transport_override(
        "ollama",
        httpx2.MockTransport(
            lambda req: httpx2.Response(
                200, json={"models": [{"name": "llama3.2:1b", "size": 1000000000}]}
            )
            if req.url.path == "/api/tags"
            else httpx2.Response(404)
        ),
    )

    static_server, base_url = _start_dist_server(DESKTOP_DIST)
    page_errors: list[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            context.set_default_timeout(8000)

            context.route_web_socket(
                "ws://127.0.0.1:8000/ws",
                lambda ws: ws.send(
                    json.dumps(
                        {
                            "event_type": "connected",
                            "payload": {"status": "ok"},
                            "timestamp": "2026-12-30T12:00:00Z",
                        }
                    )
                ),
            )

            def route_api(route: Any) -> None:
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
                path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
                headers = {
                    k: v
                    for k, v in req.headers.items()
                    if k.lower() not in {"host", "content-length"}
                }
                headers["Origin"] = base_url
                body = req.post_data_buffer if req.post_data_buffer is not None else b""
                resp = api_client.request(req.method, path, headers=headers, content=body or None)
                resp_headers = {
                    k: v
                    for k, v in resp.headers.items()
                    if k.lower() not in {"content-encoding", "transfer-encoding", "content-length"}
                }
                resp_headers["Access-Control-Allow-Origin"] = base_url
                route.fulfill(status=resp.status_code, headers=resp_headers, body=resp.content)

            context.route("http://127.0.0.1:8000/**", route_api)
            page = context.new_page()
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(base_url, wait_until="networkidle")
            page.get_by_role("heading", name="System Dashboard").wait_for()

            # 1. Sidebar collapse to 60px icon rail & smooth expand back to 236px
            aside_box_expanded = page.locator("aside.sidebar").bounding_box()
            assert aside_box_expanded is not None
            assert 220 <= aside_box_expanded["width"] <= 260

            toggle_btn = page.get_by_label("Toggle navigation sidebar")
            toggle_btn.click()
            page.wait_for_timeout(280)
            aside_box_collapsed = page.locator("aside.sidebar").bounding_box()
            assert aside_box_collapsed is not None
            assert 52 <= aside_box_collapsed["width"] <= 68
            assert toggle_btn.get_attribute("aria-expanded") == "false"

            # Clicking collapsed rail icon navigates cleanly without clipping or crash
            page.locator("nav.sidebar__nav").get_by_role("button", name="Tools").click()
            page.get_by_role("heading", name="Tools & Safety Policies").wait_for()

            toggle_btn.click()
            page.wait_for_timeout(280)
            assert toggle_btn.get_attribute("aria-expanded") == "true"

            # 2. Rapid route switching never duplicates rendered route views
            for label in ("Dashboard", "Assistant", "Approvals", "Scheduler", "History", "Dashboard"):
                page.locator("nav.sidebar__nav").get_by_role("button", name=label).click()
            page.get_by_role("heading", name="System Dashboard").wait_for()
            assert page.locator("[data-route-view]").count() == 1

            # 3. Dialog focus trap + Escape restoration (CommandPalette)
            search_trigger = page.get_by_label("Open Global Search and Command Palette")
            search_trigger.focus()
            page.keyboard.press("Control+k")
            palette = page.get_by_role("dialog", name="Global Search and Command Palette")
            palette.wait_for()
            palette_input = page.get_by_label(
                "Search workspaces, tools, memories, workflows, schedules, or executions"
            )
            palette_input.wait_for()
            # Focus should sit inside palette dialog
            is_inside = page.evaluate(
                "document.querySelector('.cmd-palette__panel')?.contains(document.activeElement)"
            )
            assert is_inside is True
            # Tab twice stays trapped inside modal
            page.keyboard.press("Tab")
            page.keyboard.press("Tab")
            still_inside = page.evaluate(
                "document.querySelector('.cmd-palette__panel')?.contains(document.activeElement)"
            )
            assert still_inside is True
            page.keyboard.press("Escape")
            assert page.locator(".cmd-palette__panel").count() == 0
            # Focus restored cleanly back to trigger button
            restored = page.evaluate(
                "document.activeElement?.getAttribute('aria-label') === 'Open Global Search and Command Palette'"
            )
            assert restored is True

            # 4. Assistant long conversation smart scroll behavior
            page.locator("nav.sidebar__nav").get_by_role("button", name="Assistant").click()
            page.get_by_text("Message #12:").wait_for()
            page.evaluate(
                """
                (() => {
                  const el = document.querySelector('.assistant-page__messages');
                  if (el) { el.scrollTop = 0; el.dispatchEvent(new Event('scroll')); }
                })()
                """
            )
            scroll_top = page.evaluate(
                "document.querySelector('.assistant-page__messages')?.scrollTop ?? -1"
            )
            assert scroll_top == 0

            # 5. Multi-resolution layout scalability verification (1280x720 to 2560x1440)
            screenshot_dir = os.environ.get("PAB_CAPTURE_SCREENSHOT_DIR")
            if screenshot_dir:
                out = Path(screenshot_dir)
                out.mkdir(parents=True, exist_ok=True)
                page.set_viewport_size({"width": 1440, "height": 900})
                page.wait_for_timeout(120)
                page.screenshot(path=str(out / "assistant_1440.png"))

            viewports = [
                (1280, 720),
                (1366, 768),
                (1440, 900),
                (1600, 900),
                (1920, 1080),
                (2560, 1440),
            ]
            for vw, vh in viewports:
                page.set_viewport_size({"width": vw, "height": vh})
                for route_name, heading in (
                    ("Dashboard", "System Dashboard"),
                    ("Tools", "Tools & Safety Policies"),
                    ("History", "Execution & Audit History"),
                ):
                    page.locator("nav.sidebar__nav").get_by_role("button", name=route_name).click()
                    page.get_by_role("heading", name=heading).wait_for()
                    overflow = page.evaluate(
                        "document.documentElement.scrollWidth > window.innerWidth"
                    )
                    assert overflow is False, f"Horizontal overflow detected at {vw}x{vh} on {route_name}"
                    if screenshot_dir and route_name == "Dashboard" and vw in (1280, 1920):
                        page.wait_for_timeout(150)
                        page.screenshot(path=str(Path(screenshot_dir) / f"dashboard_{vw}.png"))
                    if screenshot_dir and route_name == "Tools" and vw == 1440:
                        page.wait_for_timeout(150)
                        page.screenshot(path=str(Path(screenshot_dir) / "tools_1440.png"))

            # 6. Reduced-motion accessibility mode verification
            page.emulate_media(reduced_motion="reduce")
            page.locator("nav.sidebar__nav").get_by_role("button", name="Approvals").click()
            page.get_by_role("heading", name="Approval Center").wait_for()
            anim_duration = page.evaluate(
                "getComputedStyle(document.querySelector('[data-route-view]')).animationDuration"
            )
            assert anim_duration in ("0s", "0.01ms", "1e-05s")

            assert page_errors == [], f"Unexpected uncaught page errors: {page_errors}"
            browser.close()
    finally:
        static_server.shutdown()
        static_server.server_close()
