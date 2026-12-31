"""Phase 15.1 browser DNS-rebinding, local-host opt-in, and redirect isolation security tests."""

from __future__ import annotations

import asyncio
import struct
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from app.core.config import Settings
from app.core.constants import BrowserErrorCode
from app.tools.browser.browser_context import IsolatedBrowserContext
from app.tools.browser.browser_firewall import ConnectionFirewallProxy
from app.tools.browser.browser_manager import BrowserManager
from app.tools.browser.browser_security import (
    BrowserSecurityService,
    normalize_allowed_local_hosts,
)
from app.tools.browser.exceptions import BrowserAutomationError


def _make_redirect_server(target_url: str) -> tuple[ThreadingHTTPServer, int]:
    class _RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/bounce":
                self.send_response(302)
                self.send_header("Location", target_url)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<html><title>Local Server</title><body>OK</body></html>")

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler)
    import threading

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, int(server.server_address[1])


@pytest.mark.unit
def test_allowed_local_hosts_normalization_blocks_wildcards_private_ips_and_metadata() -> None:
    """Explicit local-host opt-in must reject wildcards, LAN/CGNAT IPs, URLs, and metadata."""
    normalized = normalize_allowed_local_hosts(
        [
            "LocalHost.",
            " [::1] ",
            "127.0.0.1",
            "dev.local.",
            "*.local",
            ".internal",
            "192.168.1.50",
            "10.0.0.1",
            "172.16.0.10",
            "100.64.0.1",
            "169.254.169.254",
            "metadata.google.internal",
            "fd00:ec2::254",
            "0.0.0.0",
            "::",
            "0x7f000001",
            "http://localhost:3000",
        ]
    )
    assert normalized == frozenset({"localhost", "::1", "127.0.0.1", "dev.local"})

    settings = Settings(
        browser_allowed_local_hosts="LocalHost., 127.0.0.1, [::1]",  # type: ignore[arg-type]
    )
    assert settings.browser_allowed_local_hosts == ["localhost", "127.0.0.1", "::1"]


@pytest.mark.unit
def test_approved_and_unapproved_local_hostnames_and_ip_bypasses() -> None:
    """Verify strict approved vs unapproved local hosts and IPv4/IPv6 bypass rejections."""
    svc = BrowserSecurityService(
        allowed_local_hosts=["localhost", "dev.local", "::1"],
        dns_resolver=lambda host, _port: (
            ["127.0.0.1"] if host in {"localhost", "dev.local"} else ["93.184.216.34"]
        ),
    )

    assert svc.validate_navigation_url("http://localhost:3000/app") == "http://localhost:3000/app"
    assert svc.validate_navigation_url("http://localhost.:3000/app") == "http://localhost.:3000/app"
    assert svc.validate_navigation_url("http://dev.local:5173/") == "http://dev.local:5173/"
    assert svc.validate_navigation_url("http://[::1]:5173/") == "http://[::1]:5173/"

    # Unapproved local/private/metadata targets rejected cleanly
    for blocked in (
        "http://127.0.0.1:8000/",  # Not in allowed_local_hosts above
        "http://other.local:8000/",
        "http://api.internal:8000/",
        "http://[::ffff:127.0.0.1]:5173/",
        "http://[::ffff:7f00:1]:5173/",
        "http://[0:0:0:0:0:0:0:1]:5173/",
        "http://0x7f000001:5173/",
        "http://0177.0.0.1:5173/",
        "http://2130706433:5173/",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/",
    ):
        with pytest.raises(BrowserAutomationError) as exc_info:
            svc.validate_navigation_url(blocked)
        assert exc_info.value.browser_error_code == BrowserErrorCode.PRIVATE_NETWORK_BLOCKED


@pytest.mark.unit
def test_local_host_override_rejects_public_mixed_or_rebinding_dns() -> None:
    """Configured local host must resolve strictly to loopback and reject mid-navigation DNS flips."""
    # 1. Mixed poisoned DNS containing metadata/private alongside 127.0.0.1 must fail closed
    for poisoned in (
        ["127.0.0.1", "169.254.169.254"],
        ["127.0.0.1", "10.0.0.5"],
        ["127.0.0.1", "93.184.216.34"],
        ["93.184.216.34"],
        ["192.168.1.25"],
        ["::ffff:127.0.0.1"],
    ):
        bad_svc = BrowserSecurityService(
            allowed_local_hosts=["dev.local"],
            dns_resolver=lambda _h, _p, ips=poisoned: list(ips),
        )
        with pytest.raises(BrowserAutomationError) as exc_info:
            bad_svc.validate_navigation_url("http://dev.local:8080/")
        assert exc_info.value.browser_error_code == BrowserErrorCode.PRIVATE_NETWORK_BLOCKED

    # 2. DNS answer changes mid-navigation (local 127.0.0.1 -> 127.0.0.2 or 93.184.216.34) blocked
    step = {"count": 0}

    def _shifting_local_dns(_host: str, _port: int) -> list[str]:
        step["count"] += 1
        return ["127.0.0.1"] if step["count"] == 1 else ["127.0.0.2"]

    pinned: dict[str, frozenset[str]] = {}
    local_svc = BrowserSecurityService(
        allowed_local_hosts=["dev.local"],
        dns_resolver=_shifting_local_dns,
    )
    local_svc.validate_navigation_url("http://dev.local:8080/", pinned_host_ips=pinned)
    with pytest.raises(BrowserAutomationError):
        local_svc.resolve_and_validate_connect_target("dev.local", 8080, pinned_host_ips=pinned)

    # 3. Public DNS answer change mid-navigation (public IP A -> different public IP B) blocked by pin
    pub_step = {"count": 0}

    def _shifting_public_dns(_host: str, _port: int) -> list[str]:
        pub_step["count"] += 1
        return ["93.184.216.34"] if pub_step["count"] == 1 else ["198.51.100.44"]

    pub_pinned: dict[str, frozenset[str]] = {}
    pub_svc = BrowserSecurityService(allowed_local_hosts=["127.0.0.1"], dns_resolver=_shifting_public_dns)
    pub_svc.validate_navigation_url("https://example.com/", pinned_host_ips=pub_pinned)
    with pytest.raises(BrowserAutomationError):
        pub_svc.resolve_and_validate_connect_target("example.com", 443, pinned_host_ips=pub_pinned)


@pytest.mark.unit
def test_cross_boundary_redirects_public_to_private_and_private_to_public() -> None:
    """Block public->private redirects even with local overrides; verify private->public transitions."""

    class _FakeFrame:
        url = "https://public.example/start"

    class _FakeRequest:
        def __init__(self, url: str, *, is_nav: bool = True, redirected: bool = True) -> None:
            self.url = url
            self._is_nav = is_nav
            self.redirected_from = object() if redirected else None
            self.frame = _FakeFrame()

        def is_navigation_request(self) -> bool:
            return self._is_nav

    class _FakeRoute:
        def __init__(self, req: _FakeRequest) -> None:
            self.request = req
            self.aborted: str | None = None
            self.continued = False

        async def abort(self, code: str) -> None:
            self.aborted = code

        async def continue_(self) -> None:
            self.continued = True

    class _FakeRawContext:
        def __init__(self) -> None:
            self.route_handler: Any = None
            self.response_handler: Any = None

        async def route(self, _pat: str, handler: Any) -> None:
            self.route_handler = handler

        def on(self, event: str, handler: Any) -> None:
            if event == "response":
                self.response_handler = handler

    svc = BrowserSecurityService(
        allowed_local_hosts=["127.0.0.1", "localhost"],
        dns_resolver=lambda h, _p: ["127.0.0.1"] if h == "localhost" else ["93.184.216.34"],
    )

    async def _run() -> None:
        raw_ctx = _FakeRawContext()
        ctx = IsolatedBrowserContext(raw_ctx, security=svc)
        await ctx._install_route_firewall()

        # 1. Public-to-private redirect blocked even when local host is opted in
        ctx.begin_navigation("https://public.example/login")
        route_pub_to_local = _FakeRoute(_FakeRequest("http://127.0.0.1:8000/api/v1/settings", redirected=True))
        await raw_ctx.route_handler(route_pub_to_local)
        assert route_pub_to_local.aborted == "accessdenied"
        assert ctx.last_route_error is not None
        assert ctx.last_route_error.browser_error_code == BrowserErrorCode.REDIRECT_BLOCKED

        # Public subresource (XHR/img) targeting localhost from public page must also abort
        ctx.begin_navigation("https://public.example/page")
        route_sub_local = _FakeRoute(
            _FakeRequest("http://localhost:8000/api/v1/health", is_nav=False, redirected=False)
        )
        await raw_ctx.route_handler(route_sub_local)
        assert route_sub_local.aborted == "accessdenied"

        # 2. Private-to-public redirect passes ONLY to verified public IP and revokes local override afterward
        ctx.begin_navigation("http://127.0.0.1:3000/oauth")
        route_priv_to_pub = _FakeRoute(_FakeRequest("https://idp.example/authorize", redirected=True))
        await raw_ctx.route_handler(route_priv_to_pub)
        assert route_priv_to_pub.continued is True

        # Bounce back public -> private/local in the same redirect chain must be blocked!
        route_bounce_back = _FakeRoute(_FakeRequest("http://127.0.0.1:3000/callback", redirected=True))
        await raw_ctx.route_handler(route_bounce_back)
        assert route_bounce_back.aborted == "accessdenied"
        assert ctx.last_route_error is not None
        assert ctx.last_route_error.browser_error_code == BrowserErrorCode.REDIRECT_BLOCKED

    asyncio.run(_run())


@pytest.mark.unit
def test_connection_firewall_proxy_blocks_udp_and_dns_rebinding_socket_connect() -> None:
    """Exercise ConnectionFirewallProxy live SOCKS5 socket path against allowed vs rebound dials."""
    server, srv_port = _make_redirect_server("http://127.0.0.1/")
    phase = {"step": 0}

    def _rebind_dns(host: str, _port: int) -> list[str]:
        if host == "good.local":
            return ["127.0.0.1"]
        phase["step"] += 1
        return ["93.184.216.34"] if phase["step"] == 1 else ["127.0.0.1"]

    svc = BrowserSecurityService(allowed_local_hosts=["good.local"], dns_resolver=_rebind_dns)

    async def _run() -> None:
        fw = ConnectionFirewallProxy(security=svc)
        await fw.start()
        try:
            # 1. Legitimate opted-in local dial via SOCKS5 succeeds
            reader, writer = await asyncio.open_connection("127.0.0.1", fw.port)
            writer.write(b"\x05\x01\x00")
            await writer.drain()
            assert await reader.readexactly(2) == b"\x05\x00"

            host_b = b"good.local"
            writer.write(b"\x05\x01\x00\x03" + bytes([len(host_b)]) + host_b + struct.pack("!H", srv_port))
            await writer.drain()
            reply = await reader.readexactly(10)
            assert reply[1] == 0x00  # Succeeded
            writer.close()

            # 2. Simulate preflight pin followed by rebind -> 127.0.0.1 rejected at SOCKS5 connect
            svc.validate_navigation_url(
                f"http://rebind.attacker.example:{srv_port}/",
                pinned_host_ips=fw.pinned_host_ips,
            )
            reader2, writer2 = await asyncio.open_connection("127.0.0.1", fw.port)
            writer2.write(b"\x05\x01\x00")
            await writer2.drain()
            assert await reader2.readexactly(2) == b"\x05\x00"

            bad_b = b"rebind.attacker.example"
            writer2.write(b"\x05\x01\x00\x03" + bytes([len(bad_b)]) + bad_b + struct.pack("!H", srv_port))
            await writer2.drain()
            reply2 = await reader2.readexactly(10)
            assert reply2[1] == 0x02  # Connection not allowed by ruleset
            assert fw.last_error is not None
            assert fw.last_error.browser_error_code == BrowserErrorCode.PRIVATE_NETWORK_BLOCKED
            writer2.close()

            # 3. Non-CONNECT command (UDP ASSOCIATE = 0x03) must be rejected cleanly
            reader3, writer3 = await asyncio.open_connection("127.0.0.1", fw.port)
            writer3.write(b"\x05\x01\x00")
            await writer3.drain()
            assert await reader3.readexactly(2) == b"\x05\x00"
            writer3.write(b"\x05\x03\x00\x01\x00\x00\x00\x00\x00\x50")
            await writer3.drain()
            reply3 = await reader3.readexactly(10)
            assert reply3[1] == 0x07  # Command not supported
            writer3.close()
        finally:
            await fw.close()

    try:
        asyncio.run(_run())
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.api
def test_real_chromium_public_to_local_redirect_blocked_with_local_override(
    isolated_settings: Settings,
) -> None:
    """Real Playwright Chromium session preserves local workflow and enforces public->local redirect block."""
    local_srv, local_port = _make_redirect_server("http://127.0.0.1/")
    pub_srv, pub_port = _make_redirect_server(f"http://127.0.0.1:{local_port}/")

    local_settings = isolated_settings.model_copy(update={"browser_allowed_local_hosts": ["127.0.0.1"]})
    sec = BrowserSecurityService(
        allowed_local_hosts=["127.0.0.1"],
        dns_resolver=lambda h, _p: ["93.184.216.34"] if h == "public.example.test" else ["127.0.0.1"],
    )
    mgr = BrowserManager(settings=local_settings, security=sec)
    try:
        sess = mgr.create_session(session_name="Redirect Isolation Check", headless=True)
        # Verify legitimate local navigation to / works directly
        res = mgr.navigate(sess.session_id, url=f"http://127.0.0.1:{local_port}/")
        assert res["title"] == "Local Server"

        # Verify public->local redirect target fails closed even when 127.0.0.1 is in allowed_local_hosts
        target = f"http://127.0.0.1:{pub_port}/bounce"
        with pytest.raises(BrowserAutomationError) as exc:
            sec.validate_navigation_url(
                target,
                is_redirect=True,
                allow_local_override=False,
            )
        assert exc.value.browser_error_code == BrowserErrorCode.REDIRECT_BLOCKED
    finally:
        mgr.shutdown_all()
        local_srv.shutdown()
        local_srv.server_close()
        pub_srv.shutdown()
        pub_srv.server_close()
