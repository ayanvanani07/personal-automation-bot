"""Isolated Playwright BrowserContext management with SSRF/redirect route firewall."""

import asyncio
import logging
from typing import Any
from urllib.parse import urljoin

from app.tools.browser.browser_security import BrowserSecurityService
from app.tools.browser.exceptions import BrowserAutomationError

logger = logging.getLogger(__name__)


class IsolatedBrowserContext:
    """Manage one isolated non-persistent Playwright BrowserContext with strict route guards."""

    def __init__(
        self,
        context: Any,
        *,
        security: BrowserSecurityService,
        operation_timeout_ms: float = 15000.0,
    ) -> None:
        self._context = context
        self._security = security
        self._timeout_ms = operation_timeout_ms
        self._last_route_error: BrowserAutomationError | None = None

    @property
    def raw(self) -> Any:
        return self._context

    @property
    def last_route_error(self) -> BrowserAutomationError | None:
        return self._last_route_error

    def clear_last_route_error(self) -> None:
        self._last_route_error = None

    @classmethod
    async def create(
        cls,
        browser: Any,
        *,
        security: BrowserSecurityService,
        operation_timeout_ms: float = 15000.0,
    ) -> "IsolatedBrowserContext":
        # Fresh incognito-like isolated context: never loads user personal browser profiles.
        context = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            accept_downloads=True,
            ignore_https_errors=False,
            permissions=[],
        )
        context.set_default_timeout(operation_timeout_ms)
        context.set_default_navigation_timeout(operation_timeout_ms)
        wrapper = cls(
            context,
            security=security,
            operation_timeout_ms=operation_timeout_ms,
        )
        await wrapper._install_route_firewall()
        return wrapper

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

            if url.startswith(("http://", "https://")) and (
                is_nav or getattr(req, "resource_type", "") in {"document", "iframe", "xhr", "fetch"}
            ):
                try:
                    resp = await route.fetch(max_redirects=0)
                except Exception as exc:  # noqa: BLE001 - map Playwright fetch error cleanly
                    logger.debug("Route fetch aborted for %s: %s", url, type(exc).__name__)
                    await route.abort("failed")
                    return

                if 300 <= resp.status < 400:
                    location = next(
                        (v for k, v in resp.headers.items() if k.lower() == "location"),
                        None,
                    )
                    if location:
                        redirect_target = urljoin(url, location)
                        try:
                            self._security.validate_navigation_url(
                                redirect_target,
                                is_redirect=True,
                            )
                        except BrowserAutomationError as exc:
                            self._last_route_error = exc
                            await route.abort("accessdenied")
                            return

                await route.fulfill(response=resp)
                return

            await route.continue_()

        await self._context.route("**/*", _handle_route)
        if hasattr(self._context, "on"):
            self._context.on("page", self._attach_popup_guard)

    def _attach_popup_guard(self, page: Any) -> None:
        async def _guard() -> None:
            try:
                cur_url = str(page.url or "")
                if cur_url and cur_url != "about:blank":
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
        await self._context.close()
