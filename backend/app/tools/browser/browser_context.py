"""Isolated Playwright BrowserContext management with connection-time SSRF & multi-hop redirect firewall."""

import asyncio
import logging
from typing import Any
from urllib.parse import urljoin

from app.core.constants import BrowserErrorCode
from app.tools.browser.browser_firewall import ConnectionFirewallProxy
from app.tools.browser.browser_security import BrowserSecurityService
from app.tools.browser.exceptions import BrowserAutomationError

logger = logging.getLogger(__name__)
MAX_REDIRECT_HOPS = 8


class IsolatedBrowserContext:
    """Manage one isolated non-persistent BrowserContext with SOCKS5 connection & multi-hop redirect guards."""

    def __init__(
        self,
        context: Any,
        *,
        security: BrowserSecurityService,
        firewall: ConnectionFirewallProxy | None = None,
        operation_timeout_ms: float = 15000.0,
    ) -> None:
        self._context = context
        self._security = security
        self._firewall = firewall
        self._timeout_ms = operation_timeout_ms
        self._last_route_error: BrowserAutomationError | None = None
        self._redirect_hops: int = 0

    @property
    def raw(self) -> Any:
        return self._context

    @property
    def firewall(self) -> ConnectionFirewallProxy | None:
        return self._firewall

    @property
    def last_route_error(self) -> BrowserAutomationError | None:
        return self._last_route_error or (self._firewall.last_error if self._firewall else None)

    def clear_last_route_error(self) -> None:
        self._last_route_error = None
        self._redirect_hops = 0
        if self._firewall is not None:
            self._firewall.clear_last_error()

    @classmethod
    async def create(
        cls,
        browser: Any,
        *,
        security: BrowserSecurityService,
        operation_timeout_ms: float = 15000.0,
    ) -> "IsolatedBrowserContext":
        firewall = ConnectionFirewallProxy(security=security)
        await firewall.start()
        try:
            # Fresh incognito-like isolated context routing all TCP dials through SOCKS5 firewall.
            context = await browser.new_context(
                viewport={"width": 1280, "height": 800},
                accept_downloads=True,
                ignore_https_errors=False,
                permissions=[],
                proxy={"server": firewall.proxy_url},
            )
            context.set_default_timeout(operation_timeout_ms)
            context.set_default_navigation_timeout(operation_timeout_ms)
            wrapper = cls(
                context,
                security=security,
                firewall=firewall,
                operation_timeout_ms=operation_timeout_ms,
            )
            await wrapper._install_route_firewall()
            return wrapper
        except Exception:
            await firewall.close()
            raise

    async def _install_route_firewall(self) -> None:
        async def _handle_route(route: Any) -> None:
            req = route.request
            url = str(req.url)
            if url == "about:blank":
                await route.continue_()
                return

            is_nav = bool(req.is_navigation_request())
            is_redirect = req.redirected_from is not None

            # Allow safe inline subresources (data:image/*, blob:) for rendering unless top-level nav
            if not is_nav and url.startswith(("data:image/", "blob:")):
                await route.continue_()
                return

            try:
                self._security.validate_navigation_url(url, is_redirect=is_redirect)
            except BrowserAutomationError as exc:
                self._last_route_error = exc
                await route.abort("accessdenied")
                return

            await route.continue_()

        def _on_response(resp: Any) -> None:
            status_code = getattr(resp, "status", 0)
            if not (300 <= int(status_code) < 400):
                return
            if self._firewall is not None:
                self._firewall.mark_redirect_seen()
            headers = getattr(resp, "headers", None) or {}
            location = next(
                (v for k, v in headers.items() if str(k).lower() == "location"),
                None,
            )
            if not location:
                return
            self._redirect_hops += 1
            if self._redirect_hops > MAX_REDIRECT_HOPS:
                self._last_route_error = BrowserAutomationError(
                    BrowserErrorCode.REDIRECT_BLOCKED,
                    f"Blocked HTTP redirect chain exceeding {MAX_REDIRECT_HOPS} hops.",
                )
                return
            target = urljoin(str(resp.url), str(location))
            try:
                self._security.validate_navigation_url(
                    target,
                    is_redirect=True,
                    resolve_dns=False,
                )
            except BrowserAutomationError as exc:
                self._last_route_error = exc

        await self._context.route("**/*", _handle_route)
        if hasattr(self._context, "on"):
            self._context.on("response", _on_response)
            self._context.on("page", self._attach_popup_guard)

    def _attach_popup_guard(self, page: Any) -> None:
        async def _guard() -> None:
            try:
                if hasattr(page, "opener") and await page.opener() is None:
                    return
                cur_url = str(page.url or "")
                if cur_url and not cur_url.startswith(("about:blank", "chrome-error://")):
                    self._security.validate_navigation_url(cur_url, is_redirect=True)
            except BrowserAutomationError as exc:
                self._last_route_error = exc
                try:
                    await page.close()
                except Exception as close_exc:  # noqa: BLE001 - best-effort popup teardown
                    logger.debug("Popup close warning: %s", type(close_exc).__name__)

        if hasattr(page, "on"):
            page.on(
                "framenavigated",
                lambda *_a: asyncio.create_task(_guard()),
            )

    async def new_page(self) -> Any:
        return await self._context.new_page()

    async def close(self) -> None:
        try:
            await self._context.close()
        finally:
            if self._firewall is not None:
                await self._firewall.close()
