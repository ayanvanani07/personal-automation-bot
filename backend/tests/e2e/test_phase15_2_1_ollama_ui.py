"""Deterministic Playwright desktop UI tests for Phase 15.2.1 Ollama integration."""

from __future__ import annotations

import asyncio
import contextlib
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
def test_phase15_2_1_ollama_settings_ui_lifecycle(api_client: TestClient) -> None:
    """Exercise Ollama status, config, model listing/selection/download/delete, inference, cancel, and disconnect."""
    if not (DESKTOP_DIST / "index.html").exists():
        pytest.skip("desktop/dist/index.html not built; run `npm run build` in desktop/")

    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]

    mock_state: dict[str, Any] = {
        "online": False,
        "fail_chat": False,
        "slow_chat": False,
        "hold_chat_route": False,
        "models": [
            {
                "name": "llama3.2:1b",
                "size": 1_300_000_000,
                "details": {"family": "llama", "parameter_size": "1B", "quantization_level": "Q4_K_M"},
            },
            {
                "name": "qwen2.5:1.5b",
                "size": 1_000_000_000,
                "details": {"family": "qwen2", "parameter_size": "1.5B", "quantization_level": "Q4_0"},
            },
        ],
    }

    class _UITransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            if not mock_state["online"]:
                raise httpx2.ConnectError("Connection refused")
            if request.url.path == "/api/tags":
                return httpx2.Response(200, json={"models": mock_state["models"]})
            if request.url.path == "/api/version":
                return httpx2.Response(200, json={"version": "0.6.3"})
            if request.url.path == "/api/pull":
                body = json.loads(request.content.decode("utf-8"))
                pulled = str(body["model"])
                if not any(m["name"] == pulled for m in mock_state["models"]):
                    mock_state["models"].append(
                        {"name": pulled, "size": 2_000_000_000, "details": {"parameter_size": "3B"}}
                    )
                ndjson = (
                    b'{"status":"pulling manifest"}\n'
                    b'{"status":"downloading","digest":"sha256:ui","total":2000,"completed":1000}\n'
                    b'{"status":"verifying sha256 digest"}\n'
                    b'{"status":"success"}\n'
                )
                return httpx2.Response(200, content=ndjson)
            if request.url.path == "/api/delete":
                target = str(json.loads(request.content.decode("utf-8"))["model"])
                mock_state["models"] = [m for m in mock_state["models"] if m["name"] != target]
                return httpx2.Response(200, json={})
            if request.url.path == "/api/chat":
                if mock_state["fail_chat"]:
                    return httpx2.Response(500, json={"error": "model requires more system memory"})
                if mock_state["slow_chat"]:
                    await asyncio.sleep(5.0)
                body = json.loads(request.content.decode("utf-8"))
                if body.get("stream"):
                    ndjson = (
                        b'{"model":"qwen2.5:1.5b","message":{"role":"assistant","content":"Ollama "},"done":false}\n'
                        b'{"model":"qwen2.5:1.5b","message":{"role":"assistant","content":"live stream!"},"done":true,"done_reason":"stop","prompt_eval_count":9,"eval_count":4}\n'
                    )
                    return httpx2.Response(200, content=ndjson)
                return httpx2.Response(
                    200,
                    json={
                        "model": str(body["model"]),
                        "message": {"role": "assistant", "content": '{"ok": true}'},
                        "done": True,
                        "done_reason": "stop",
                    },
                )
            return httpx2.Response(404)

    factory.set_transport_override("ollama", _UITransport())

    static_server, base_url = _start_static_dist_server(DESKTOP_DIST)
    console_errors: list[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 900})
            context.set_default_timeout(10000)

            context.route_web_socket("ws://127.0.0.1:8000/ws", lambda ws: ws.send(json.dumps({"event_type": "connected", "payload": {}, "timestamp": "2027-01-01T00:00:00Z"})))

            pending_routes: list[Any] = []

            def handle_api_route(route: Any) -> None:
                req = route.request
                parsed = urlparse(req.url)
                if mock_state["hold_chat_route"] and parsed.path in {
                    "/api/v1/ai/generate",
                    "/api/v1/ai/generate/stream",
                }:
                    pending_routes.append(route)
                    return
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
            page.get_by_role("heading", name="Ollama", exact=True).wait_for()

            # 1. Offline connect shows DISCONNECTED + readable error
            page.get_by_role("button", name="Connect", exact=True).click()
            page.get_by_text("DISCONNECTED").first.wait_for()

            # 2. Save Ollama configuration (timeouts, temperature, max_tokens, streaming)
            page.get_by_label("Ollama server URL").fill("http://127.0.0.1:11434")
            page.get_by_label("Ollama connection timeout seconds").fill("8")
            page.get_by_label("Ollama timeout seconds").fill("45")
            page.get_by_label("Ollama default temperature").fill("0.3")
            page.get_by_label("Ollama max output tokens").fill("512")
            page.get_by_role("button", name="Save Configuration").click()
            page.get_by_text("Ollama Configuration Saved").wait_for()

            # 3. Connect online -> discovers installed models & renders list with sizes
            mock_state["online"] = True
            page.get_by_role("button", name="Connect", exact=True).click()
            page.get_by_text("CONNECTED").first.wait_for()
            installed_list = page.get_by_label("Installed Ollama models")
            installed_list.get_by_text("llama3.2:1b").first.wait_for()
            installed_list.get_by_text("qwen2.5:1.5b").first.wait_for()

            # 4. Select active model
            installed_list.locator(".ai-settings__installed-row", has_text="qwen2.5:1.5b").get_by_role(
                "button", name="Use Model"
            ).click()
            page.get_by_text("Selected 'qwen2.5:1.5b' for ollama.").wait_for()

            # 5. Pull model with confirmation -> progress -> auto-refresh
            page.get_by_label("Ollama model tag to download").fill("llama3.2:3b")
            page.get_by_role("button", name="Download Model...").click()
            page.get_by_role("dialog").get_by_role("button", name="Confirm Download").click()
            page.get_by_label("Model download progress").get_by_text("COMPLETED").wait_for(timeout=10000)
            installed_list.get_by_text("llama3.2:3b").first.wait_for(timeout=10000)

            # 6. Delete model with explicit confirmation
            row_to_delete = installed_list.locator(".ai-settings__installed-row", has_text="llama3.2:3b")
            row_to_delete.get_by_role("button", name="Delete").click()
            page.get_by_role("dialog").get_by_role("button", name="Delete Model").click()
            page.get_by_text("Model Deleted").wait_for()
            assert installed_list.locator(".ai-settings__installed-row", has_text="llama3.2:3b").count() == 0

            # 7. Inference test (streaming text)
            page.get_by_role("button", name="Run Provider Test").click()
            page.get_by_text("Ollama live stream!").wait_for(timeout=10000)
            page.get_by_text("Completed in").wait_for()

            # 8. Error handling in inference test
            mock_state["fail_chat"] = True
            page.get_by_role("button", name="Run Provider Test").click()
            page.get_by_role("alert").get_by_text("Insufficient local system memory", exact=False).wait_for()
            mock_state["fail_chat"] = False

            # 8b. Cancel an in-flight inference request safely via Cancel Request
            mock_state["hold_chat_route"] = True
            page.get_by_role("button", name="Run Provider Test").click()
            page.get_by_role("button", name="Cancel Request").wait_for()
            page.get_by_role("button", name="Cancel Request").click()
            page.get_by_role("alert").get_by_text("Inference request cancelled by user.").wait_for()
            mock_state["hold_chat_route"] = False
            for held in pending_routes:
                with contextlib.suppress(Exception):
                    held.abort()
            pending_routes.clear()

            # 9. Disconnect confirmation
            page.locator("article", has=page.get_by_role("heading", name="Ollama", exact=True)).get_by_role(
                "button", name="Disconnect"
            ).click()
            page.get_by_role("dialog").get_by_role("button", name="Disconnect").click()
            page.get_by_text("Provider Disconnected").wait_for()

            assert console_errors == [], f"Unexpected browser console errors: {console_errors}"
            browser.close()
    finally:
        static_server.shutdown()
        static_server.server_close()
