"""Deterministic Playwright desktop UI tests for Phase 15.2.4 OpenRouter integration."""

from __future__ import annotations

import asyncio
import functools
import json
import threading
import time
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


class _SlowStreamHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()

    def do_POST(self) -> None:
        content_len = int(self.headers.get("Content-Length", "0") or "0")
        if content_len > 0:
            self.rfile.read(content_len)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        time.sleep(3.0)


def _start_slow_sse_server() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _SlowStreamHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}"


@pytest.mark.e2e
def test_phase15_2_4_openrouter_settings_pricing_filters_streaming_cancellation_and_errors(
    api_client: TestClient,
) -> None:
    """Exercise OpenRouter UI config, pricing segregation, filters, test generation, cancellation, cooldown & remove key."""
    if not (DESKTOP_DIST / "index.html").exists():
        pytest.skip("desktop/dist/index.html not built; run `npm run build` in desktop/")

    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    ui_secret = "sk-or-v1-PlaywrightOpenRouterUiSecret0011"

    mock_state: dict[str, Any] = {
        "mode": "ok",
        "models": [
            {
                "id": "openrouter/free",
                "name": "OpenRouter: Free Models Router",
                "context_length": 131072,
                "pricing": {"prompt": "0", "completion": "0"},
                "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                "supported_parameters": ["temperature", "max_tokens", "response_format"],
                "top_provider": {"max_completion_tokens": 8192},
                "active": True,
            },
            {
                "id": "qwen/qwen3-coder:free",
                "name": "Qwen: Qwen3 Coder (free)",
                "context_length": 262144,
                "pricing": {"prompt": "0", "completion": "0"},
                "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                "supported_parameters": ["tools", "temperature", "max_tokens"],
                "top_provider": {"max_completion_tokens": 4096},
                "active": True,
            },
            {
                "id": "openai/gpt-4o",
                "name": "OpenAI: GPT-4o",
                "context_length": 128000,
                "pricing": {"prompt": "0.0000025", "completion": "0.00001"},
                "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
                "supported_parameters": ["tools", "temperature", "max_tokens", "response_format"],
                "active": True,
            },
            {
                "id": "claimed/no-pricing:free",
                "name": "Unverified Pricing Model",
                "context_length": 32768,
                "pricing": None,
                "active": True,
            },
            {
                "id": "offline/unavailable:free",
                "name": "Offline Unavailable Model",
                "context_length": 16384,
                "pricing": {"prompt": "0", "completion": "0"},
                "active": False,
            },
        ],
    }

    class _OpenRouterUITransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            if mock_state["mode"] == "slow_stream" and request.url.path.endswith("/chat/completions"):
                await asyncio.sleep(8.0)
                return httpx2.Response(
                    200,
                    content=b'data: {"model":"qwen/qwen3-coder:free","choices":[{"index":0,"delta":{"content":"Late"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n',
                )
            if mock_state["mode"] == "cooldown":
                return httpx2.Response(
                    429,
                    headers={"retry-after": "2", "x-ratelimit-limit": "20", "x-ratelimit-remaining": "0"},
                    json={"error": {"message": f"Too many requests per minute for key {ui_secret}."}},
                )
            if request.url.path.endswith("/models"):
                return httpx2.Response(
                    200,
                    headers={"x-ratelimit-limit": "20", "x-ratelimit-remaining": "19"},
                    json={"data": mock_state["models"]},
                )
            if request.url.path.endswith("/chat/completions"):
                body = json.loads(request.content.decode("utf-8"))
                if body.get("stream"):
                    sse = (
                        b'data: {"model":"qwen/qwen3-coder:free","choices":[{"index":0,"delta":{"content":"OpenRouter "}}]}\n\n'
                        b'data: {"model":"qwen/qwen3-coder:free","choices":[{"index":0,"delta":{"content":"Verified Free!"},"finish_reason":"stop"}],"usage":{"prompt_tokens":10,"completion_tokens":4,"total_tokens":14}}\n\n'
                        b"data: [DONE]\n\n"
                    )
                    return httpx2.Response(200, content=sse)
                return httpx2.Response(
                    200,
                    json={"model": str(body["model"]), "choices": [{"message": {"content": "OR OK"}, "finish_reason": "stop"}]},
                )
            return httpx2.Response(404)

    factory.set_transport_override("openrouter", _OpenRouterUITransport())

    static_server, base_url = _start_static_dist_server(DESKTOP_DIST)
    slow_server, slow_url = _start_slow_sse_server()
    console_errors: list[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 900})
            context.set_default_timeout(12000)

            context.route_web_socket(
                "ws://127.0.0.1:8000/ws",
                lambda ws: ws.send(json.dumps({"event_type": "connected", "payload": {}, "timestamp": "2027-01-01T00:00:00Z"})),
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
                if mock_state["mode"] == "slow_stream" and parsed.path == "/api/v1/ai/generate/stream":
                    route.continue_(url=f"{slow_url}/stream")
                    return
                path_with_query = parsed.path + (f"?{parsed.query}" if parsed.query else "")
                headers = {k: v for k, v in req.headers.items() if k.lower() not in {"host", "content-length"}}
                headers["Origin"] = base_url
                body_bytes = req.post_data_buffer if req.post_data_buffer is not None else b""
                resp = api_client.request(req.method, path_with_query, headers=headers, content=body_bytes if body_bytes else None)
                resp_headers = {k: v for k, v in resp.headers.items() if k.lower() not in {"content-encoding", "transfer-encoding", "content-length"}}
                resp_headers["Access-Control-Allow-Origin"] = base_url
                route.fulfill(status=resp.status_code, headers=resp_headers, body=resp.content)

            context.route("http://127.0.0.1:8000/**", handle_api_route)

            page = context.new_page()
            page.on("pageerror", lambda err: console_errors.append(str(err)))
            page.goto(base_url, wait_until="networkidle")

            # Open Settings -> AI Configuration
            page.locator("nav").get_by_role("button", name="Settings", exact=False).first.click()
            page.get_by_role("tab", name="AI Configuration").click()

            or_card = page.locator(
                "article",
                has=page.get_by_role("heading", name="OpenRouter", exact=True),
            )
            or_card.wait_for()
            or_card.get_by_text("UNCONFIGURED").first.wait_for()
            or_card.get_by_text("FREE MODELS ONLY").first.wait_for()

            # 1. Save encrypted API key + runtime settings
            or_card.get_by_label("OpenRouter API key").fill(ui_secret)
            or_card.get_by_role("button", name="Save Key").click()
            page.get_by_text("API Key Encrypted").wait_for()
            or_card.get_by_text("API KEY STORED (DPAPI)").first.wait_for()
            assert ui_secret not in page.content()

            or_card.get_by_label("OpenRouter connection timeout seconds").fill("12")
            or_card.get_by_label("OpenRouter timeout seconds").fill("45")
            or_card.get_by_label("OpenRouter default temperature").fill("0.25")
            or_card.get_by_label("OpenRouter max output tokens").fill("1024")
            or_card.get_by_role("button", name="Save OpenRouter Configuration").click()
            page.get_by_text("OpenRouter Configuration Saved").wait_for()

            # 2. Connect OpenRouter -> displays categorized catalog with clear pricing & capability distinction
            or_card.get_by_role("button", name="Connect OpenRouter").click()
            or_card.get_by_text("CONNECTED").first.wait_for()

            catalog = or_card.get_by_label("Discovered OpenRouter models")
            catalog.get_by_text("qwen/qwen3-coder:free").first.wait_for()
            catalog.get_by_text("openai/gpt-4o").first.wait_for()
            catalog.get_by_text("claimed/no-pricing:free").first.wait_for()
            catalog.get_by_text("offline/unavailable:free").first.wait_for()

            # Verify paid, missing-pricing, and unavailable rows have disabled select buttons
            assert catalog.get_by_role("button", name="Use OpenRouter model openai/gpt-4o").is_disabled()
            assert catalog.get_by_role("button", name="Use OpenRouter model claimed/no-pricing:free").is_disabled()
            assert catalog.get_by_role("button", name="Use OpenRouter model offline/unavailable:free").is_disabled()

            # Verify search and pricing filter work cleanly
            or_card.get_by_label("Filter OpenRouter models").select_option("pricing_unavailable")
            catalog.get_by_text("claimed/no-pricing:free").first.wait_for()
            assert catalog.locator(".ai-settings__installed-row", has_text="qwen/qwen3-coder:free").count() == 0

            or_card.get_by_label("Filter OpenRouter models").select_option("all")
            or_card.get_by_label("Search OpenRouter models").fill("qwen")
            catalog.get_by_text("qwen/qwen3-coder:free").first.wait_for()
            assert catalog.locator(".ai-settings__installed-row", has_text="openai/gpt-4o").count() == 0
            or_card.get_by_label("Search OpenRouter models").fill("")

            # 3. Select verified free model, set default, test streaming inference & cancellation
            catalog.get_by_role("button", name="Use OpenRouter model qwen/qwen3-coder:free").click()
            page.get_by_text("Selected 'qwen/qwen3-coder:free' for openrouter.").wait_for()
            or_card.get_by_role("button", name="Set OpenRouter Default").click()
            page.get_by_text("Switched active AI provider to 'openrouter'.").wait_for()

            page.get_by_role("button", name="Run Provider Test").click()
            page.get_by_text("OpenRouter Verified Free!").wait_for(timeout=10000)

            # Request cancellation during held slow stream
            mock_state["mode"] = "slow_stream"
            page.get_by_role("button", name="Run Provider Test").click()
            cancel_btn = page.get_by_role("button", name="Cancel Request")
            cancel_btn.wait_for(timeout=5000)
            cancel_btn.click()
            page.get_by_text("Inference request cancelled by user.").first.wait_for(timeout=5000)
            mock_state["mode"] = "ok"

            # 4. Free-only toggle requires confirmation dialog and unlocks paid selection cleanly without silent switch
            free_toggle = or_card.get_by_label("OpenRouter free models only")
            free_toggle.click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for()
            dialog.get_by_role("button", name="Allow Paid Models").click()
            page.get_by_text("Paid OpenRouter Models Allowed").wait_for()
            or_card.get_by_text("PAID MODELS ALLOWED").first.wait_for()
            assert not free_toggle.is_checked()
            assert catalog.get_by_role("button", name="Use OpenRouter model openai/gpt-4o").is_enabled()

            # Restore strict free-only restriction
            free_toggle.click()
            page.get_by_text("Free Models Only Restored").wait_for()
            or_card.get_by_text("FREE MODELS ONLY").first.wait_for()
            assert free_toggle.is_checked()
            assert catalog.get_by_role("button", name="Use OpenRouter model openai/gpt-4o").is_disabled()

            # 5. Cooldown error handling & Remove Key confirmation
            mock_state["mode"] = "cooldown"
            page.get_by_role("button", name="Run Provider Test").click()
            or_card.get_by_text("COOLDOWN", exact=False).first.wait_for(timeout=10000)
            assert ui_secret not in page.content()

            mock_state["mode"] = "ok"
            time.sleep(2.3)
            retry_btn = or_card.get_by_role("button", name="Retry OpenRouter")
            retry_btn.wait_for(timeout=8000)
            retry_btn.click()
            or_card.get_by_text("CONNECTED").first.wait_for(timeout=8000)

            or_card.get_by_role("button", name="Remove Key").click()
            page.get_by_role("dialog").get_by_role("button", name="Remove API Key").click()
            page.get_by_text("API Key Removed").wait_for()
            or_card.get_by_text("UNCONFIGURED").first.wait_for()

            assert console_errors == [], f"Unexpected browser console errors: {console_errors}"
            browser.close()
    finally:
        slow_server.shutdown()
        slow_server.server_close()
        static_server.shutdown()
        static_server.server_close()
