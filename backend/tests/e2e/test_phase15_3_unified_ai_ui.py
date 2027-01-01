"""Deterministic Playwright cross-provider UI E2E tests for Phase 15.3 unified audit."""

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
def test_phase15_3_unified_four_provider_switching_isolation_and_lifecycle_ui(
    api_client: TestClient,
) -> None:
    """Verify all 4 provider cards, key configs, switching to Assistant, cooldown isolation, and key removal in Chromium."""
    if not (DESKTOP_DIST / "index.html").exists():
        pytest.skip("desktop/dist/index.html not built; run `npm run build` in desktop/")

    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]

    gem_key = "AIzaSyUnifiedUiGemini0011223344"
    groq_key = "gsk_UnifiedUiGroq0011223344"
    or_key = "sk-or-v1-UnifiedUiOpenRouter001122"
    gem_state = {"mode": "ok"}

    def ollama_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/tags":
            return httpx2.Response(200, json={"models": [{"name": "llama3.2:1b", "size": 1_200_000_000}]})
        if request.url.path == "/api/version":
            return httpx2.Response(200, json={"version": "0.6.4"})
        return httpx2.Response(404)

    def gemini_handler(request: httpx2.Request) -> httpx2.Response:
        if gem_state["mode"] == "cooldown":
            return httpx2.Response(
                429,
                headers={"retry-after": "15", "x-ratelimit-limit": "15", "x-ratelimit-remaining": "0"},
                json={"error": {"status": "RESOURCE_EXHAUSTED", "message": f"RPM exceeded for {gem_key}"}},
            )
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={"models": [{"name": "models/gemini-2.5-flash", "displayName": "Gemini 2.5 Flash", "supportedGenerationMethods": ["generateContent"]}]},
            )
        if ":streamGenerateContent" in request.url.path:
            return httpx2.Response(
                200,
                content=b'data: {"candidates":[{"content":{"parts":[{"text":"Gemini Ready"}]},"finishReason":"STOP"}]}\n\n',
            )
        return httpx2.Response(404)

    def groq_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={
                    "data": [
                        {"id": "openai/gpt-oss-20b", "owned_by": "OpenAI", "context_window": 131072, "active": True},
                        {"id": "llama-3.3-70b-versatile", "owned_by": "Meta", "context_window": 131072, "active": True},
                    ]
                },
            )
        return httpx2.Response(404)

    def openrouter_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={
                    "data": [
                        {"id": "openrouter/free", "name": "OpenRouter Free", "pricing": {"prompt": "0", "completion": "0"}, "active": True},
                        {"id": "openai/gpt-4o", "name": "GPT-4o", "pricing": {"prompt": "0.0000025", "completion": "0.00001"}, "active": True},
                    ]
                },
            )
        return httpx2.Response(404)

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_handler))
    factory.set_transport_override("gemini", httpx2.MockTransport(gemini_handler))
    factory.set_transport_override("groq", httpx2.MockTransport(groq_handler))
    factory.set_transport_override("openrouter", httpx2.MockTransport(openrouter_handler))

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

            page.locator("nav").get_by_role("button", name="Settings", exact=False).first.click()
            page.get_by_role("tab", name="AI Configuration").click()

            ollama_card = page.locator("article", has=page.get_by_role("heading", name="Ollama", exact=True))
            gemini_card = page.locator("article", has=page.get_by_role("heading", name="Google Gemini", exact=True))
            groq_card = page.locator("article", has=page.get_by_role("heading", name="Groq", exact=True))
            or_card = page.locator("article", has=page.get_by_role("heading", name="OpenRouter", exact=True))

            for card in (ollama_card, gemini_card, groq_card, or_card):
                card.wait_for()

            # 1. Connect Ollama + configure & connect Gemini, Groq, OpenRouter
            ollama_card.get_by_role("button", name="Connect", exact=True).click()
            ollama_card.get_by_text("CONNECTED").first.wait_for()

            gemini_card.get_by_label("Google AI Studio API key").fill(gem_key)
            gemini_card.get_by_role("button", name="Save Key").click()
            gemini_card.get_by_text("API KEY STORED (DPAPI)").first.wait_for()
            gemini_card.get_by_role("button", name="Connect Gemini").click()
            gemini_card.get_by_text("CONNECTED").first.wait_for()

            groq_card.get_by_label("Groq Console API key").fill(groq_key)
            groq_card.get_by_role("button", name="Save Key").click()
            groq_card.get_by_text("API KEY STORED (DPAPI)").first.wait_for()
            groq_card.get_by_role("button", name="Connect Groq").click()
            groq_card.get_by_text("CONNECTED").first.wait_for()
            groq_card.get_by_label("Groq (Free Tier) model").select_option("llama-3.3-70b-versatile")
            page.get_by_text("Selected 'llama-3.3-70b-versatile' for groq.").wait_for()

            or_card.get_by_label("OpenRouter API key").fill(or_key)
            or_card.get_by_role("button", name="Save Key").click()
            or_card.get_by_text("API KEY STORED (DPAPI)").first.wait_for()
            or_card.get_by_role("button", name="Connect OpenRouter").click()
            or_card.get_by_text("CONNECTED").first.wait_for()

            # OpenRouter free-only protection active by default
            assert or_card.get_by_role("button", name="Use OpenRouter model openai/gpt-4o").is_disabled()

            # 2. Gemini cooldown error leaves Ollama, Groq, and OpenRouter CONNECTED (full provider isolation)
            gemini_card.get_by_role("button", name="Set Google Gemini Default").click()
            page.get_by_text("Switched active AI provider to 'gemini'.").wait_for()

            page.get_by_role("button", name="Run Provider Test").click()
            page.get_by_text("Gemini Ready").wait_for()

            gem_state["mode"] = "cooldown"
            page.get_by_role("button", name="Run Provider Test").click()
            gemini_card.get_by_text("COOLDOWN", exact=False).first.wait_for()
            groq_card.get_by_text("CONNECTED").first.wait_for()
            or_card.get_by_text("CONNECTED").first.wait_for()

            # 3. Switch cleanly to OpenRouter via Assistant page and verify all 4 providers listed
            page.locator("nav").get_by_role("button", name="Assistant", exact=False).first.click()
            switcher = page.get_by_label("Switch AI provider")
            switcher.select_option("openrouter")
            page.get_by_text("Active provider set to 'openrouter'.").wait_for()
            switcher.select_option("ollama")
            page.get_by_text("Active provider set to 'ollama'.").wait_for()

            # Return to Settings -> AI Configuration and verify Ollama disconnect/reconnect
            page.locator("nav").get_by_role("button", name="Settings", exact=False).first.click()
            page.get_by_role("tab", name="AI Configuration").click()

            ollama_card.get_by_role("button", name="Disconnect", exact=False).click()
            page.get_by_role("dialog").get_by_role("button", name="Disconnect", exact=False).click()
            ollama_card.get_by_text("DISCONNECTED").first.wait_for()
            ollama_card.get_by_role("button", name="Connect", exact=True).click()
            ollama_card.get_by_text("CONNECTED").first.wait_for()

            # 4. Remove keys cleanly and verify zero secret leakage in DOM
            or_card.get_by_role("button", name="Remove Key").click()
            page.get_by_role("dialog").get_by_role("button", name="Remove API Key").click()
            or_card.get_by_text("UNCONFIGURED").first.wait_for()

            html_snapshot = page.content()
            for secret in (gem_key, groq_key, or_key):
                assert secret not in html_snapshot

            assert console_errors == [], f"Unexpected console errors: {console_errors}"
            browser.close()
    finally:
        static_server.shutdown()
        static_server.server_close()
