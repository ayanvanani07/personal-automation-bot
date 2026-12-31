"""Validated navigation service enforcing pre-flight URL & redirect checks."""

import logging

from app.core.constants import BrowserErrorCode
from app.events.event_types import EventType
from app.tools.browser.browser_events import BrowserEventPublisher
from app.tools.browser.browser_security import (
    BrowserSecurityService,
    sanitize_url_for_display,
)
from app.tools.browser.browser_session import BrowserSession, ManagedPage
from app.tools.browser.exceptions import BrowserAutomationError

logger = logging.getLogger(__name__)


async def _refresh_page_meta(managed: ManagedPage) -> None:
    try:
        managed.url = str(managed.page.url or "about:blank")
    except Exception as exc:  # noqa: BLE001 - best-effort URL snapshot
        logger.debug("Unable to read page URL: %s", type(exc).__name__)
    try:
        managed.title = (str(await managed.page.title() or "")).strip()[:300] or managed.url
    except Exception as exc:  # noqa: BLE001 - best-effort title snapshot
        logger.debug("Unable to read page title: %s", type(exc).__name__)


class BrowserNavigationService:
    """Perform security-validated navigation, history traversal, and reloads."""

    def __init__(
        self,
        *,
        security: BrowserSecurityService,
        events: BrowserEventPublisher | None = None,
        timeout_ms: float = 15000.0,
    ) -> None:
        self._security = security
        self._events = events or BrowserEventPublisher()
        self._timeout_ms = timeout_ms

    async def navigate(
        self,
        session: BrowserSession,
        *,
        url: str,
        page_id: str | None = None,
        wait_until: str = "load",
    ) -> dict[str, object]:
        managed = session.get_page(page_id)
        session.isolated_context.begin_navigation(url)
        safe_url = self._security.validate_navigation_url(
            url,
            is_redirect=False,
            pinned_host_ips=session.isolated_context.pinned_host_ips,
        )
        managed.is_loading = True
        self._events.emit(
            EventType.BROWSER_NAVIGATION_STARTED,
            {
                "session_id": str(session.session_id),
                "page_id": managed.page_id,
                "url": safe_url,
            },
        )

        try:
            response = await managed.page.goto(
                safe_url,
                wait_until=wait_until,
                timeout=self._timeout_ms,
            )
            # Check if route firewall intercepted a redirect
            route_err = session.isolated_context.last_route_error
            if route_err is not None:
                raise route_err

            await _refresh_page_meta(managed)
            # Post-navigation final URL validation in case JS pushed restricted history/URL
            if managed.url != "about:blank":
                self._security.validate_navigation_url(managed.url, is_redirect=True)

            session.touch()
            status_code = response.status if response is not None else None
            self._events.emit(
                EventType.BROWSER_NAVIGATION_COMPLETED,
                {
                    "session_id": str(session.session_id),
                    "page_id": managed.page_id,
                    "url": managed.url,
                    "title": managed.title,
                    "status_code": status_code,
                },
            )
            return {
                "session_id": str(session.session_id),
                "page_id": managed.page_id,
                "url": sanitize_url_for_display(managed.url),
                "title": managed.title,
                "status_code": status_code,
            }
        except BrowserAutomationError as exc:
            self._events.emit(
                EventType.BROWSER_NAVIGATION_FAILED,
                {
                    "session_id": str(session.session_id),
                    "page_id": managed.page_id,
                    "error_code": exc.browser_error_code.value,
                    "error": exc.message,
                },
            )
            raise
        except Exception as exc:
            route_err = session.isolated_context.last_route_error
            if route_err is not None:
                self._events.emit(
                    EventType.BROWSER_NAVIGATION_FAILED,
                    {
                        "session_id": str(session.session_id),
                        "page_id": managed.page_id,
                        "error_code": route_err.browser_error_code.value,
                        "error": route_err.message,
                    },
                )
                raise route_err from exc
            msg = str(exc)
            code = (
                BrowserErrorCode.NAVIGATION_TIMEOUT
                if "timeout" in msg.lower()
                else BrowserErrorCode.NAVIGATION_BLOCKED
            )
            err = BrowserAutomationError(
                code,
                f"Navigation failed: {msg[:240]}",
                details={"url": sanitize_url_for_display(safe_url)},
            )
            self._events.emit(
                EventType.BROWSER_NAVIGATION_FAILED,
                {
                    "session_id": str(session.session_id),
                    "page_id": managed.page_id,
                    "error_code": code.value,
                    "error": err.message,
                },
            )
            raise err from exc
        finally:
            managed.is_loading = False

    async def go_back(self, session: BrowserSession, *, page_id: str | None = None) -> dict[str, object]:
        managed = session.get_page(page_id)
        try:
            await managed.page.go_back(timeout=self._timeout_ms)
            await _refresh_page_meta(managed)
            session.touch()
            return {
                "session_id": str(session.session_id),
                "page_id": managed.page_id,
                "url": sanitize_url_for_display(managed.url),
                "title": managed.title,
            }
        except Exception as exc:
            raise BrowserAutomationError(
                BrowserErrorCode.INTERACTION_FAILED,
                f"Could not navigate back: {exc}",
            ) from exc

    async def go_forward(self, session: BrowserSession, *, page_id: str | None = None) -> dict[str, object]:
        managed = session.get_page(page_id)
        try:
            await managed.page.go_forward(timeout=self._timeout_ms)
            await _refresh_page_meta(managed)
            session.touch()
            return {
                "session_id": str(session.session_id),
                "page_id": managed.page_id,
                "url": sanitize_url_for_display(managed.url),
                "title": managed.title,
            }
        except Exception as exc:
            raise BrowserAutomationError(
                BrowserErrorCode.INTERACTION_FAILED,
                f"Could not navigate forward: {exc}",
            ) from exc

    async def reload(self, session: BrowserSession, *, page_id: str | None = None) -> dict[str, object]:
        managed = session.get_page(page_id)
        session.isolated_context.clear_last_route_error()
        try:
            await managed.page.reload(timeout=self._timeout_ms)
            if session.isolated_context.last_route_error is not None:
                raise session.isolated_context.last_route_error
            await _refresh_page_meta(managed)
            session.touch()
            return {
                "session_id": str(session.session_id),
                "page_id": managed.page_id,
                "url": sanitize_url_for_display(managed.url),
                "title": managed.title,
            }
        except BrowserAutomationError:
            raise
        except Exception as exc:
            raise BrowserAutomationError(
                BrowserErrorCode.NAVIGATION_TIMEOUT
                if "timeout" in str(exc).lower()
                else BrowserErrorCode.INTERACTION_FAILED,
                f"Page reload failed: {exc}",
            ) from exc
