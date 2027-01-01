"""Deterministic Playwright desktop UI tests for Phase 15.2.2 Google Gemini integration."""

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
def test_phase15_2_2_gemini_settings_assistant_and_error_lifecycle(api_client: TestClient) -> None:
    """Exercise Gemini API key storage/removal, connect, discovery, inference, errors, switching, and disconnect."""
    if not (DESKTOP_DIST / "index.html").exists():
        pytest.skip("desktop/dist/index.html not built; run `npm run build` in desktop/")

    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    ui_secret = "AIzaPlaywrightUiSecretToken12345"

    mock_state: dict[str, Any] = {
        "quota_fail": False,
        "models": [
            {
                "name": "models/gemini-3-flash-preview",
                "displayName": "Gemini 3 Flash Preview",
                "inputTokenLimit": 1048576,
                "outputTokenLimit": 65536,
                "supportedGenerationMethods": ["generateContent"],
            },
            {
                "name": "models/gemini-4-hydrogen",
                "displayName": "Gemini 4 Hydrogen",
                "inputTokenLimit": 1048576,
                "outputTokenLimit": 32768,
                "supportedGenerationMethods": ["generateContent"],
            },
            {
                "name": "models/gemini-3.1-pro-preview",
                "displayName": "Gemini 3.1 Pro Preview",
                "supportedGenerationMethods": ["generateContent"],
            },
        ],
    }

    class _GeminiUITransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            if mock_state["quota_fail"]:
                return httpx2.Response(
                    429,
                    json={
                        "error": {
                            "status": "RESOURCE_EXHAUSTED",
                            "message": f"You exceeded free_tier daily quota for {ui_secret}",
                        }
                    },
                )
            if request.url.path.endswith("/models"):
                return httpx2.Response(200, json={"models": mock_state["models"]})
            if request.url.path.endswith(":streamGenerateContent"):
                sse = (
                    b'data: {"candidates":[{"content":{"parts":[{"text":"Gemini "}]}}]}\n\n'
                    b'data: {"candidates":[{"content":{"parts":[{"text":"Live Stream!"}]},"finishReason":"STOP"}],"usageMetadata":{"promptTokenCount":6,"candidatesTokenCount":3,"totalTokenCount":9}}\n\n'
                )
                return httpx2.Response(200, content=sse)
            if request.url.path.endswith(":generateContent"):
                return httpx2.Response(
                    200,
                    json={
                        "candidates": [{"content": {"parts": [{"text": "Gemini OK"}]}, "finishReason": "STOP"}],
                    },
                )
            return httpx2.Response(404)

    factory.set_transport_override("gemini", _GeminiUITransport())

    static_server, base_url = _start_static_dist_server(DESKTOP_DIST)
    console_errors: list[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 900})
            context.set_default_timeout(10000)

            context.route_web_socket(
                "ws://127.0.0.1:8000/ws",
                lambda ws: ws.send(
                    json.dumps(
                        {
                            "event_type": "connected",
                            "payload": {},
                            "timestamp": "2027-01-01T00:00:00Z",
                        }
                    )
                ),
            )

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

            # Open Settings -> AI Configuration
            page.locator("nav").get_by_role("button", name="Settings", exact=False).first.click()
            page.get_by_role("tab", name="AI Configuration").click()

            gemini_card = page.locator(
                "article",
                has=page.get_by_role("heading", name="Google Gemini", exact=True),
            )
            gemini_card.wait_for()
            gemini_card.get_by_text("UNCONFIGURED").first.wait_for()
            gemini_card.get_by_text("MISSING API KEY").first.wait_for()

            # 1. Save write-only encrypted API key
            gemini_card.get_by_label("Google AI Studio API key").fill(ui_secret)
            gemini_card.get_by_role("button", name="Save Key").click()
            page.get_by_text("API Key Encrypted").wait_for()
            gemini_card.get_by_text("API KEY STORED (DPAPI)").first.wait_for()
            assert ui_secret not in page.content()

            # 2. Save independent Gemini runtime config
            gemini_card.get_by_label("Gemini connection timeout seconds").fill("7")
            gemini_card.get_by_label("Gemini timeout seconds").fill("55")
            gemini_card.get_by_label("Gemini default temperature").fill("0.4")
            gemini_card.get_by_label("Gemini max output tokens").fill("1024")
            gemini_card.get_by_role("button", name="Save Gemini Configuration").click()
            page.get_by_text("Gemini Configuration Saved").wait_for()

            # 3. Connect Gemini -> discovers Free Tier models & hides Pro model
            gemini_card.get_by_role("button", name="Connect Gemini").click()
            gemini_card.get_by_text("CONNECTED").first.wait_for()
            model_list = gemini_card.get_by_label("Discovered Gemini models")
            model_list.get_by_text("gemini-3-flash-preview").first.wait_for()
            model_list.get_by_text("gemini-4-hydrogen").first.wait_for()
            assert model_list.locator(".ai-settings__installed-row", has_text="gemini-3.1-pro-preview").count() == 0

            # 4. Select model + set Google Gemini as Default Provider
            model_list.locator(".ai-settings__installed-row", has_text="gemini-4-hydrogen").get_by_role(
                "button", name="Use Model"
            ).click()
            page.get_by_text("Selected 'gemini-4-hydrogen' for gemini.").wait_for()
            gemini_card.get_by_role("button", name="Set Google Gemini Default").click()
            page.get_by_text("Switched active AI provider to 'gemini'.").wait_for()

            # 5. Inference test (streaming text)
            page.get_by_role("button", name="Run Provider Test").click()
            page.get_by_text("Gemini Live Stream!").wait_for(timeout=10000)
            page.get_by_text("Completed in").wait_for()

            # 6. Quota error handling without exposing key
            mock_state["quota_fail"] = True
            page.get_by_role("button", name="Run Provider Test").click()
            page.get_by_role("alert").get_by_text("free-tier quota is exhausted", exact=False).first.wait_for()
            assert ui_secret not in page.content()

            # 7. Switch manually in Assistant workspace between Gemini and Ollama
            page.locator("nav").get_by_role("button", name="Assistant", exact=False).first.click()
            switcher = page.get_by_label("Switch AI provider")
            switcher.select_option("ollama")
            page.get_by_text("Active provider set to 'ollama'.").wait_for()
            switcher.select_option("gemini")
            page.get_by_text("Active provider set to 'gemini'.").wait_for()

            # 8. Return to Settings -> Remove Key confirmation & Disconnect confirmation
            page.locator("nav").get_by_role("button", name="Settings", exact=False).first.click()
            page.get_by_role("tab", name="AI Configuration").click()
            gemini_card.get_by_role("button", name="Remove Key").click()
            page.get_by_role("dialog").get_by_role("button", name="Remove API Key").click()
            page.get_by_text("API Key Removed").wait_for()
            gemini_card.get_by_text("UNCONFIGURED").first.wait_for()

            mock_state["quota_fail"] = False
            gemini_card.get_by_label("Google AI Studio API key").fill(ui_secret)
            gemini_card.get_by_role("button", name="Save Key").click()
            page.get_by_text("API Key Encrypted").wait_for()
            gemini_card.get_by_role("button", name="Disconnect").click()
            page.get_by_role("dialog").get_by_role("button", name="Disconnect").click()
            page.get_by_text("Provider Disconnected").wait_for()

            assert console_errors == [], f"Unexpected browser console errors: {console_errors}"
            browser.close()
    finally:
        static_server.shutdown()
        static_server.server_close()
