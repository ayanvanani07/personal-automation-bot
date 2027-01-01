"""Deterministic Playwright desktop UI tests for Phase 15.2.3 Groq remediation."""

from __future__ import annotations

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


@pytest.mark.e2e
def test_phase15_2_3_groq_settings_rate_limit_cooldown_retry_and_switching(
    api_client: TestClient,
) -> None:
    """Exercise Groq API key security, discovery, streaming, 429 cooldown + retry, switching, and disconnect."""
    if not (DESKTOP_DIST / "index.html").exists():
        pytest.skip("desktop/dist/index.html not built; run `npm run build` in desktop/")

    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    ui_secret = "gsk_PlaywrightGroqUiSecret00112233"

    mock_state: dict[str, Any] = {
        "mode": "ok",
        "models": [
            {"id": "openai/gpt-oss-20b", "owned_by": "OpenAI", "context_window": 131072, "max_completion_tokens": 65536, "active": True},
            {"id": "qwen/qwen3.8-27b", "owned_by": "Alibaba Cloud", "context_window": 131072, "max_completion_tokens": 16384, "active": True},
            {"id": "meta-llama/llama-prompt-guard-2-22m", "owned_by": "Meta", "context_window": 512, "active": True},
            {"id": "whisper-large-v3", "owned_by": "OpenAI", "active": True},
        ],
    }

    class _GroqUITransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            if mock_state["mode"] == "tpm_cooldown":
                return httpx2.Response(
                    429,
                    headers={
                        "retry-after": "2",
                        "x-ratelimit-limit-tokens": "8000",
                        "x-ratelimit-remaining-tokens": "0",
                        "x-ratelimit-reset-tokens": "2s",
                    },
                    json={"error": {"message": f"Rate limit reached on tokens per minute (TPM) for key {ui_secret}."}},
                )
            if request.url.path.endswith("/models"):
                return httpx2.Response(
                    200,
                    headers={"x-ratelimit-limit-requests": "100", "x-ratelimit-remaining-requests": "99"},
                    json={"data": mock_state["models"]},
                )
            if request.url.path.endswith("/chat/completions"):
                body = json.loads(request.content.decode("utf-8"))
                if body.get("stream"):
                    sse = (
                        b'data: {"model":"openai/gpt-oss-20b","choices":[{"index":0,"delta":{"content":"Groq "}}]}\n\n'
                        b'data: {"model":"openai/gpt-oss-20b","choices":[{"index":0,"delta":{"content":"Live Stream!"},"finish_reason":"stop"}],"usage":{"prompt_tokens":8,"completion_tokens":3,"total_tokens":11}}\n\n'
                        b"data: [DONE]\n\n"
                    )
                    return httpx2.Response(200, content=sse)
                return httpx2.Response(
                    200,
                    json={"model": str(body["model"]), "choices": [{"message": {"content": "Groq OK"}, "finish_reason": "stop"}]},
                )
            return httpx2.Response(404)

    factory.set_transport_override("groq", _GroqUITransport())

    static_server, base_url = _start_static_dist_server(DESKTOP_DIST)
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

            groq_card = page.locator(
                "article",
                has=page.get_by_role("heading", name="Groq", exact=True),
            )
            groq_card.wait_for()
            groq_card.get_by_text("UNCONFIGURED").first.wait_for()

            # 1. Store encrypted key + save independent Groq config
            groq_card.get_by_label("Groq Console API key").fill(ui_secret)
            groq_card.get_by_role("button", name="Save Key").click()
            page.get_by_text("API Key Encrypted").wait_for()
            groq_card.get_by_text("API KEY STORED (DPAPI)").first.wait_for()
            assert ui_secret not in page.content()

            groq_card.get_by_label("Groq connection timeout seconds").fill("6")
            groq_card.get_by_label("Groq timeout seconds").fill("35")
            groq_card.get_by_label("Groq default temperature").fill("0.3")
            groq_card.get_by_label("Groq max output tokens").fill("768")
            groq_card.get_by_role("button", name="Save Groq Configuration").click()
            page.get_by_text("Groq Configuration Saved").wait_for()

            # 2. Connect Groq -> discovers live chat models cleanly & filters prompt-guard/whisper
            groq_card.get_by_role("button", name="Connect Groq").click()
            groq_card.get_by_text("CONNECTED").first.wait_for()
            model_list = groq_card.get_by_label("Discovered Groq models")
            model_list.get_by_text("openai/gpt-oss-20b").first.wait_for()
            model_list.get_by_text("qwen/qwen3.8-27b").first.wait_for()
            assert model_list.locator(".ai-settings__installed-row", has_text="llama-prompt-guard-2-22m").count() == 0
            assert model_list.locator(".ai-settings__installed-row", has_text="whisper-large-v3").count() == 0

            # Select model & set Groq default
            model_list.locator(".ai-settings__installed-row", has_text="qwen/qwen3.8-27b").get_by_role(
                "button", name="Use Model"
            ).click()
            page.get_by_text("Selected 'qwen/qwen3.8-27b' for groq.").wait_for()
            groq_card.get_by_role("button", name="Set Groq Default").click()
            page.get_by_text("Switched active AI provider to 'groq'.").wait_for()

            # 3. Inference test -> live stream
            page.get_by_role("button", name="Run Provider Test").click()
            page.get_by_text("Groq Live Stream!").wait_for(timeout=10000)

            # 4. Trigger 429 TPM rate limit with 2s cooldown -> shows cooldown state & recovers via Retry button
            mock_state["mode"] = "tpm_cooldown"
            page.get_by_role("button", name="Run Provider Test").click()
            page.get_by_role("alert").get_by_text("token-per-minute (TPM)", exact=False).first.wait_for(timeout=10000)
            groq_card.get_by_text("COOLDOWN", exact=False).first.wait_for()
            assert ui_secret not in page.content()

            mock_state["mode"] = "ok"
            # Wait cleanly past the 2s cooldown until Retry button becomes enabled
            time.sleep(2.3)
            retry_btn = groq_card.get_by_role("button", name="Retry Groq")
            retry_btn.wait_for(timeout=8000)
            retry_btn.click()
            groq_card.get_by_text("CONNECTED").first.wait_for(timeout=8000)

            # 5. Switch manually in Assistant cleanly -> remove key & disconnect
            page.locator("nav").get_by_role("button", name="Assistant", exact=False).first.click()
            switcher = page.get_by_label("Switch AI provider")
            switcher.select_option("ollama")
            page.get_by_text("Active provider set to 'ollama'.").wait_for()
            switcher.select_option("groq")
            page.get_by_text("Active provider set to 'groq'.").wait_for()

            page.locator("nav").get_by_role("button", name="Settings", exact=False).first.click()
            page.get_by_role("tab", name="AI Configuration").click()
            groq_card.get_by_role("button", name="Disconnect").click()
            page.get_by_role("dialog").get_by_role("button", name="Disconnect").click()
            page.get_by_text("Provider Disconnected").wait_for()

            assert console_errors == [], f"Unexpected browser console errors: {console_errors}"
            browser.close()
    finally:
        static_server.shutdown()
        static_server.server_close()
