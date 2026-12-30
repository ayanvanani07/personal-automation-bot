"""Central BrowserManager coordinating Playwright lifecycle, sessions, security, and tools."""

import logging
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.constants import BrowserErrorCode
from app.database.session import get_session_factory
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.tools.browser.browser_context import IsolatedBrowserContext
from app.tools.browser.browser_events import BrowserEventPublisher
from app.tools.browser.browser_factory import BrowserFactory, PlaywrightActorRuntime
from app.tools.browser.browser_registry import BrowserRegistry
from app.tools.browser.browser_security import BrowserSecurityService
from app.tools.browser.browser_session import BrowserSession
from app.tools.browser.browser_storage import BrowserStorageService
from app.tools.browser.download_manager import DownloadManagerService
from app.tools.browser.element_locator import BrowserElementLocatorService
from app.tools.browser.exceptions import BrowserAutomationError
from app.tools.browser.interaction import BrowserInteractionService
from app.tools.browser.navigation import BrowserNavigationService
from app.tools.browser.page_inspector import PageInspectorService
from app.tools.browser.schemas import (
    BrowserLocatorSpec,
    BrowserPageContentResponse,
    BrowserPageInfo,
    BrowserSessionResponse,
)
from app.tools.browser.screenshot_manager import ScreenshotManagerService


def _open_optional_session() -> Session | None:
    try:
        return get_session_factory()()
    except RuntimeError:
        return None


logger = logging.getLogger(__name__)


class BrowserManager:
    """Coordinate managed Playwright browser sessions cleanly across async and sync callers."""

    def __init__(
        self,
        *,
        settings: Settings,
        event_manager: EventManager | None = None,
        factory: BrowserFactory | None = None,
        security: BrowserSecurityService | None = None,
        storage: BrowserStorageService | None = None,
    ) -> None:
        self._settings = settings
        self._events = BrowserEventPublisher(event_manager)
        self._runtime = factory.runtime if factory is not None else PlaywrightActorRuntime()
        self._factory = factory or BrowserFactory(self._runtime)
        self._security = security or BrowserSecurityService(
            allowed_local_hosts=settings.browser_allowed_local_hosts,
        )
        self._storage = storage or BrowserStorageService(
            storage_dir=settings.resolved_storage_dir,
            max_download_bytes=settings.browser_max_download_bytes,
        )
        self._registry = BrowserRegistry(max_sessions=settings.browser_max_sessions)
        timeout_ms = float(settings.browser_operation_timeout_seconds) * 1000.0
        self._navigation = BrowserNavigationService(
            security=self._security,
            events=self._events,
            timeout_ms=timeout_ms,
        )
        self._locator = BrowserElementLocatorService(timeout_ms=timeout_ms)
        self._inspector = PageInspectorService(timeout_ms=timeout_ms)
        self._interaction = BrowserInteractionService(
            locator_service=self._locator,
            security=self._security,
            events=self._events,
            timeout_ms=timeout_ms,
        )
        self._screenshots = ScreenshotManagerService(
            storage=self._storage,
            events=self._events,
            timeout_ms=timeout_ms,
        )
        self._downloads = DownloadManagerService(
            storage=self._storage,
            security=self._security,
            locator_service=self._locator,
            events=self._events,
            timeout_ms=max(timeout_ms, 25000.0),
        )

    @property
    def runtime(self) -> PlaywrightActorRuntime:
        return self._runtime

    @property
    def security(self) -> BrowserSecurityService:
        return self._security

    @property
    def storage(self) -> BrowserStorageService:
        return self._storage

    @property
    def registry(self) -> BrowserRegistry:
        return self._registry

    @property
    def events(self) -> BrowserEventPublisher:
        return self._events

    @property
    def navigation(self) -> BrowserNavigationService:
        return self._navigation

    @property
    def timeout_seconds(self) -> float:
        return float(self._settings.browser_operation_timeout_seconds)

    def _cleanup_idle_if_needed(self, db: Session | None) -> None:
        idle = self._registry.find_idle_sessions(self._settings.browser_idle_timeout_seconds)
        for sess in idle:
            try:
                self.close_session(sess.session_id, db=db)
            except Exception as exc:  # noqa: BLE001 - best-effort idle session cleanup
                logger.debug("Idle browser cleanup failed for %s: %s", sess.session_id, type(exc).__name__)

    def create_session(
        self,
        *,
        session_name: str = "Managed Chromium Session",
        headless: bool | None = None,
        db: Session | None = None,
    ) -> BrowserSessionResponse:
        own_db = db is None
        session_db = db or _open_optional_session()
        try:
            self._cleanup_idle_if_needed(session_db)
            self._registry.ensure_capacity()

            effective_headless = (
                self._settings.browser_default_headless if headless is None else bool(headless)
            )
            if not effective_headless and not self._settings.browser_allow_visible_mode:
                raise BrowserAutomationError(
                    BrowserErrorCode.NAVIGATION_BLOCKED,
                    "Visible browser mode is disabled by application security settings.",
                )

            session_id = uuid4()
            timeout_ms = self._settings.browser_operation_timeout_seconds * 1000.0

            async def _launch() -> BrowserSession:
                browser = await self._factory.launch_chromium(
                    headless=effective_headless,
                    timeout_ms=timeout_ms,
                )
                try:
                    isolated_ctx = await IsolatedBrowserContext.create(
                        browser,
                        security=self._security,
                        operation_timeout_ms=timeout_ms,
                    )
                    first_page = await isolated_ctx.new_page()
                except Exception:
                    await browser.close()
                    raise

                sess = BrowserSession(
                    session_id=session_id,
                    session_name=session_name,
                    headless=effective_headless,
                    browser=browser,
                    isolated_context=isolated_ctx,
                    max_pages=self._settings.browser_max_pages_per_session,
                )
                managed = sess.register_page(first_page)

                def _on_disconnect(*_args: Any) -> None:
                    sess.mark_disconnected()
                    self._events.emit(
                        EventType.BROWSER_SESSION_DISCONNECTED,
                        {"session_id": str(sess.session_id)},
                    )

                def _on_page_close(*_args: Any) -> None:
                    sess.remove_page(managed.page_id)
                    self._events.emit(
                        EventType.BROWSER_PAGE_CLOSED,
                        {"session_id": str(sess.session_id), "page_id": managed.page_id},
                    )

                if hasattr(browser, "on"):
                    browser.on("disconnected", _on_disconnect)
                if hasattr(first_page, "on"):
                    first_page.on("close", _on_page_close)
                return sess

            try:
                sess = self._runtime.run_coro(_launch(), timeout=self._settings.browser_operation_timeout_seconds + 10.0)
            except BrowserAutomationError as exc:
                self._events.emit(
                    EventType.BROWSER_SESSION_FAILED,
                    {"session_name": session_name, "error": exc.message},
                )
                raise

            self._registry.add(sess)
            self._registry.persist_session(session_db, sess)
            self._events.emit(
                EventType.BROWSER_SESSION_CREATED,
                {
                    "session_id": str(sess.session_id),
                    "session_name": sess.session_name,
                    "headless": sess.headless,
                },
            )
            return sess.to_response()
        finally:
            if own_db and session_db is not None:
                session_db.close()

    def list_sessions(self) -> list[BrowserSessionResponse]:
        return [s.to_response() for s in self._registry.list_sessions()]

    def get_session(self, session_id: UUID) -> BrowserSessionResponse:
        sess = self._registry.get(session_id)
        return sess.to_response()

    def create_page(
        self,
        session_id: UUID,
        *,
        url: str | None = None,
        db: Session | None = None,
    ) -> BrowserPageInfo:
        sess = self._registry.get(session_id)
        if url:
            self._security.validate_navigation_url(url)

        async def _open_tab() -> Any:
            page = await sess.isolated_context.new_page()
            return sess.register_page(page)

        managed = self._runtime.run_coro(_open_tab(), timeout=self.timeout_seconds + 5.0)
        if hasattr(managed.page, "on"):
            managed.page.on(
                "close",
                lambda *_a: (
                    sess.remove_page(managed.page_id),
                    self._events.emit(
                        EventType.BROWSER_PAGE_CLOSED,
                        {"session_id": str(sess.session_id), "page_id": managed.page_id},
                    ),
                ),
            )
        self._events.emit(
            EventType.BROWSER_PAGE_CREATED,
            {"session_id": str(sess.session_id), "page_id": managed.page_id},
        )
        if url:
            self.navigate(session_id, url=url, page_id=managed.page_id, db=db)
        else:
            own_db = db is None
            sdb = db or _open_optional_session()
            try:
                self._registry.persist_session(sdb, sess)
            finally:
                if own_db and sdb is not None:
                    sdb.close()
        return BrowserPageInfo(
            page_id=managed.page_id,
            url=managed.url,
            title=managed.title,
            is_active=(managed.page_id == sess.active_page_id),
            is_loading=managed.is_loading,
            created_at=managed.created_at,
        )

    def switch_page(
        self,
        session_id: UUID,
        *,
        page_id: str,
        db: Session | None = None,
    ) -> BrowserSessionResponse:
        sess = self._registry.get(session_id)
        managed = sess.get_page(page_id)
        sess.active_page_id = managed.page_id
        sess.touch()

        async def _front() -> None:
            if hasattr(managed.page, "bring_to_front"):
                await managed.page.bring_to_front()

        self._runtime.run_coro(_front(), timeout=self.timeout_seconds)
        own_db = db is None
        sdb = db or _open_optional_session()
        try:
            self._registry.persist_session(sdb, sess)
        finally:
            if own_db and sdb is not None:
                sdb.close()
        return sess.to_response()

    def close_page(
        self,
        session_id: UUID,
        *,
        page_id: str | None = None,
        db: Session | None = None,
    ) -> BrowserSessionResponse:
        sess = self._registry.get(session_id)
        managed = sess.get_page(page_id)

        async def _close_tab() -> None:
            await managed.page.close()

        self._runtime.run_coro(_close_tab(), timeout=self.timeout_seconds)
        sess.remove_page(managed.page_id)
        self._events.emit(
            EventType.BROWSER_PAGE_CLOSED,
            {"session_id": str(sess.session_id), "page_id": managed.page_id},
        )
        own_db = db is None
        sdb = db or _open_optional_session()
        try:
            self._registry.persist_session(sdb, sess)
        finally:
            if own_db and sdb is not None:
                sdb.close()
        return sess.to_response()

    def close_session(
        self,
        session_id: UUID,
        *,
        db: Session | None = None,
    ) -> BrowserSessionResponse:
        sess = self._registry.get(session_id, allow_disconnected=True)

        async def _close_all() -> None:
            try:
                await sess.isolated_context.close()
            except Exception as exc:  # noqa: BLE001 - best-effort browser context close
                logger.debug("Browser context close warning: %s", type(exc).__name__)
            try:
                await sess.browser.close()
            except Exception as exc:  # noqa: BLE001 - best-effort browser close
                logger.debug("Browser close warning: %s", type(exc).__name__)

        if self._runtime._loop is not None:
            try:
                self._runtime.run_coro(_close_all(), timeout=10.0)
            except Exception as exc:  # noqa: BLE001 - best-effort runtime close
                logger.debug("Session close runtime warning: %s", type(exc).__name__)
        sess.mark_closed()
        response = sess.to_response()
        own_db = db is None
        sdb = db or _open_optional_session()
        try:
            self._registry.persist_session(sdb, sess)
        finally:
            if own_db and sdb is not None:
                sdb.close()
        self._registry.remove(session_id)
        self._events.emit(
            EventType.BROWSER_SESSION_CLOSED,
            {"session_id": str(session_id)},
        )
        return response

    def navigate(
        self,
        session_id: UUID,
        *,
        url: str,
        page_id: str | None = None,
        wait_until: str = "load",
        db: Session | None = None,
    ) -> dict[str, object]:
        sess = self._registry.get(session_id)
        result = self._runtime.run_coro(
            self._navigation.navigate(sess, url=url, page_id=page_id, wait_until=wait_until),
            timeout=self.timeout_seconds + 5.0,
        )
        own_db = db is None
        sdb = db or _open_optional_session()
        try:
            self._registry.persist_session(sdb, sess)
        finally:
            if own_db and sdb is not None:
                sdb.close()
        return result

    def go_back(self, session_id: UUID, *, page_id: str | None = None, db: Session | None = None) -> dict[str, object]:
        sess = self._registry.get(session_id)
        result = self._runtime.run_coro(
            self._navigation.go_back(sess, page_id=page_id),
            timeout=self.timeout_seconds + 5.0,
        )
        self._sync_session_db(sess, db)
        return result

    def go_forward(self, session_id: UUID, *, page_id: str | None = None, db: Session | None = None) -> dict[str, object]:
        sess = self._registry.get(session_id)
        result = self._runtime.run_coro(
            self._navigation.go_forward(sess, page_id=page_id),
            timeout=self.timeout_seconds + 5.0,
        )
        self._sync_session_db(sess, db)
        return result

    def reload(self, session_id: UUID, *, page_id: str | None = None, db: Session | None = None) -> dict[str, object]:
        sess = self._registry.get(session_id)
        result = self._runtime.run_coro(
            self._navigation.reload(sess, page_id=page_id),
            timeout=self.timeout_seconds + 5.0,
        )
        self._sync_session_db(sess, db)
        return result

    def _sync_session_db(self, sess: BrowserSession, db: Session | None) -> None:
        own_db = db is None
        sdb = db or _open_optional_session()
        try:
            self._registry.persist_session(sdb, sess)
        finally:
            if own_db and sdb is not None:
                sdb.close()

    def get_page_info(self, session_id: UUID, *, page_id: str | None = None) -> dict[str, Any]:
        sess = self._registry.get(session_id)
        data = self._runtime.run_coro(
            self._inspector.get_page_info(sess, page_id=page_id),
            timeout=self.timeout_seconds + 5.0,
        )
        self._sync_session_db(sess, None)
        return data

    def get_visible_text(
        self, session_id: UUID, *, page_id: str | None = None, max_chars: int = 3000
    ) -> dict[str, Any]:
        sess = self._registry.get(session_id)
        return self._runtime.run_coro(
            self._inspector.get_visible_text(sess, page_id=page_id, max_chars=max_chars),
            timeout=self.timeout_seconds + 5.0,
        )

    def get_headings(
        self, session_id: UUID, *, page_id: str | None = None, limit: int = 40
    ) -> list[dict[str, str]]:
        sess = self._registry.get(session_id)
        return self._runtime.run_coro(
            self._inspector.get_headings(sess, page_id=page_id, limit=limit),
            timeout=self.timeout_seconds + 5.0,
        )

    def get_links(
        self, session_id: UUID, *, page_id: str | None = None, limit: int = 40
    ) -> list[dict[str, str]]:
        sess = self._registry.get(session_id)
        return self._runtime.run_coro(
            self._inspector.get_links(sess, page_id=page_id, limit=limit),
            timeout=self.timeout_seconds + 5.0,
        )

    def get_buttons(
        self, session_id: UUID, *, page_id: str | None = None, limit: int = 40
    ) -> list[dict[str, Any]]:
        sess = self._registry.get(session_id)
        return self._runtime.run_coro(
            self._inspector.get_buttons(sess, page_id=page_id, limit=limit),
            timeout=self.timeout_seconds + 5.0,
        )

    def get_forms(
        self, session_id: UUID, *, page_id: str | None = None, limit: int = 10
    ) -> list[dict[str, Any]]:
        sess = self._registry.get(session_id)
        return self._runtime.run_coro(
            self._inspector.get_forms(sess, page_id=page_id, limit=limit),
            timeout=self.timeout_seconds + 5.0,
        )

    def get_full_snapshot(
        self, session_id: UUID, *, page_id: str | None = None
    ) -> BrowserPageContentResponse:
        sess = self._registry.get(session_id)
        return self._runtime.run_coro(
            self._inspector.get_full_safe_snapshot(sess, page_id=page_id),
            timeout=self.timeout_seconds + 10.0,
        )

    def click(
        self,
        session_id: UUID,
        *,
        locator: BrowserLocatorSpec,
        page_id: str | None = None,
        has_approval: bool = False,
        explicit_submit: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        sess = self._registry.get(session_id)
        res = self._runtime.run_coro(
            self._interaction.click(
                sess,
                locator=locator,
                page_id=page_id,
                has_approval=has_approval,
                explicit_submit=explicit_submit,
                dry_run=dry_run,
            ),
            timeout=self.timeout_seconds + 5.0,
        )
        self._sync_session_db(sess, None)
        return res

    def fill(
        self,
        session_id: UUID,
        *,
        locator: BrowserLocatorSpec,
        value: str,
        page_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        sess = self._registry.get(session_id)
        return self._runtime.run_coro(
            self._interaction.fill(
                sess,
                locator=locator,
                value=value,
                page_id=page_id,
                dry_run=dry_run,
            ),
            timeout=self.timeout_seconds + 5.0,
        )

    def select_option(
        self,
        session_id: UUID,
        *,
        locator: BrowserLocatorSpec,
        value: str,
        page_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        sess = self._registry.get(session_id)
        return self._runtime.run_coro(
            self._interaction.select_option(
                sess,
                locator=locator,
                value=value,
                page_id=page_id,
                dry_run=dry_run,
            ),
            timeout=self.timeout_seconds + 5.0,
        )

    def set_checked(
        self,
        session_id: UUID,
        *,
        locator: BrowserLocatorSpec,
        checked: bool,
        page_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        sess = self._registry.get(session_id)
        return self._runtime.run_coro(
            self._interaction.set_checked(
                sess,
                locator=locator,
                checked=checked,
                page_id=page_id,
                dry_run=dry_run,
            ),
            timeout=self.timeout_seconds + 5.0,
        )

    def press_key(
        self,
        session_id: UUID,
        *,
        key: str,
        locator: BrowserLocatorSpec | None = None,
        page_id: str | None = None,
        has_approval: bool = False,
        submit: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        sess = self._registry.get(session_id)
        return self._runtime.run_coro(
            self._interaction.press_key(
                sess,
                key=key,
                locator=locator,
                page_id=page_id,
                has_approval=has_approval,
                submit=submit,
                dry_run=dry_run,
            ),
            timeout=self.timeout_seconds + 5.0,
        )

    def scroll(
        self,
        session_id: UUID,
        *,
        direction: str = "down",
        amount: int = 400,
        page_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        sess = self._registry.get(session_id)
        return self._runtime.run_coro(
            self._interaction.scroll(
                sess,
                direction=direction,
                amount=amount,
                page_id=page_id,
                dry_run=dry_run,
            ),
            timeout=self.timeout_seconds + 5.0,
        )

    def capture_screenshot(
        self,
        session_id: UUID,
        *,
        page_id: str | None = None,
        full_page: bool = False,
        image_format: str = "png",
        prefix: str = "capture",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        sess = self._registry.get(session_id)
        return self._runtime.run_coro(
            self._screenshots.capture(
                sess,
                page_id=page_id,
                full_page=full_page,
                image_format=image_format,
                prefix=prefix,
                api_prefix=self._settings.api_prefix,
                dry_run=dry_run,
            ),
            timeout=self.timeout_seconds + 10.0,
        )

    def download_file(
        self,
        session_id: UUID,
        *,
        locator: BrowserLocatorSpec | None = None,
        url: str | None = None,
        page_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        sess = self._registry.get(session_id)
        return self._runtime.run_coro(
            self._downloads.download_from_page(
                sess,
                locator=locator,
                url=url,
                page_id=page_id,
                api_prefix=self._settings.api_prefix,
                dry_run=dry_run,
            ),
            timeout=max(self.timeout_seconds, 25.0) + 10.0,
        )

    def shutdown_all(self) -> None:
        """Close every active browser session and stop the Playwright reactor cleanly."""
        for sess in list(self._registry.list_sessions()):
            try:
                self.close_session(sess.session_id)
            except Exception as exc:  # noqa: BLE001 - best-effort shutdown cleanup
                logger.debug("Shutdown session close warning: %s", type(exc).__name__)
        self._runtime.shutdown()
