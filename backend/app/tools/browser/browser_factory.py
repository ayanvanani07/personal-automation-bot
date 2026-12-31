"""Dedicated Playwright asyncio reactor thread and hardened Chromium BrowserFactory."""

import asyncio
import concurrent.futures
import logging
import threading
from collections.abc import Coroutine
from typing import Any, TypeVar

from app.core.constants import BrowserErrorCode
from app.tools.browser.exceptions import BrowserAutomationError

logger = logging.getLogger(__name__)
_T = TypeVar("_T")


class PlaywrightActorRuntime:
    """Own one background asyncio event loop thread so Playwright greenlets remain thread-safe."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._playwright: Any = None
        self._started_event = threading.Event()
        self._startup_error: BaseException | None = None

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            self._started_event.set()
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.close()

    def ensure_started(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is not None and self._thread is not None and self._thread.is_alive():
                return self._loop
            self._started_event.clear()
            self._loop = None
            self._thread = threading.Thread(
                target=self._run_loop,
                name="playwright-actor-loop",
                daemon=True,
            )
            self._thread.start()

        self._started_event.wait(timeout=5.0)
        if self._loop is None:
            raise BrowserAutomationError(
                BrowserErrorCode.BROWSER_UNAVAILABLE,
                "Failed to start Playwright background asyncio runtime.",
            )
        return self._loop

    def run_coro(self, coro: Coroutine[Any, Any, _T], *, timeout: float = 30.0) -> _T:
        """Schedule an async Playwright coroutine onto the dedicated reactor thread."""
        loop = self.ensure_started()
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError as exc:
            future.cancel()
            raise BrowserAutomationError(
                BrowserErrorCode.NAVIGATION_TIMEOUT,
                f"Browser operation exceeded timeout of {timeout:.1f}s.",
            ) from exc

    async def get_or_start_playwright(self) -> Any:
        if self._playwright is not None:
            return self._playwright
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise BrowserAutomationError(
                BrowserErrorCode.PLAYWRIGHT_NOT_INSTALLED,
                "Playwright Python package is not installed in the backend environment.",
            ) from exc

        try:
            self._playwright = await async_playwright().start()
            return self._playwright
        except Exception as exc:
            msg = str(exc)
            if "executable doesn't exist" in msg.lower() or "chromium" in msg.lower():
                raise BrowserAutomationError(
                    BrowserErrorCode.BROWSER_BINARY_NOT_FOUND,
                    "Playwright Chromium browser binary is not installed or accessible.",
                ) from exc
            raise BrowserAutomationError(
                BrowserErrorCode.BROWSER_UNAVAILABLE,
                f"Playwright runtime failed to initialize: {type(exc).__name__}",
            ) from exc

    def shutdown(self) -> None:
        loop = self._loop
        if loop is None:
            return

        async def _stop_pw() -> None:
            if self._playwright is not None:
                try:
                    await self._playwright.stop()
                finally:
                    self._playwright = None

        try:
            fut = asyncio.run_coroutine_threadsafe(_stop_pw(), loop)
            fut.result(timeout=5.0)
        except Exception as exc:  # noqa: BLE001 - best-effort Playwright stop during shutdown
            logger.debug("Ignoring Playwright runtime stop error during shutdown: %s", type(exc).__name__)
        loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._thread = None
        self._loop = None


class BrowserFactory:
    """Create isolated Chromium instances with hardened non-privileged flags."""

    def __init__(self, runtime: PlaywrightActorRuntime | None = None) -> None:
        self._runtime = runtime or PlaywrightActorRuntime()

    @property
    def runtime(self) -> PlaywrightActorRuntime:
        return self._runtime

    async def launch_chromium(self, *, headless: bool = True, timeout_ms: float = 15000.0) -> Any:
        pw = await self._runtime.get_or_start_playwright()
        launch_args = [
            "--disable-background-networking",
            "--disable-sync",
            "--disable-extensions",
            "--no-first-run",
            "--no-default-browser-check",
            "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            "--proxy-bypass-list=<-loopback>",
            "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
        ]
        try:
            return await pw.chromium.launch(
                headless=headless,
                args=launch_args,
                timeout=timeout_ms,
            )
        except Exception as exc:
            text = str(exc).lower()
            if "executable doesn't exist" in text or "cannot find" in text:
                raise BrowserAutomationError(
                    BrowserErrorCode.BROWSER_BINARY_NOT_FOUND,
                    "Chromium binary was not found. Run 'playwright install chromium'.",
                ) from exc
            raise BrowserAutomationError(
                BrowserErrorCode.BROWSER_UNAVAILABLE,
                f"Failed to launch managed Chromium instance ({type(exc).__name__}).",
            ) from exc
