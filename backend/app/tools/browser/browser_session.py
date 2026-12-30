"""Managed Chromium browser session and tab/page state representation."""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from app.core.constants import BrowserErrorCode
from app.tools.browser.browser_context import IsolatedBrowserContext
from app.tools.browser.browser_security import sanitize_url_for_display
from app.tools.browser.exceptions import BrowserAutomationError
from app.tools.browser.schemas import BrowserPageInfo, BrowserSessionResponse
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)


@dataclass
class ManagedPage:
    """Metadata and handle wrapper for a single page/tab inside a BrowserSession."""

    page_id: str
    page: Any
    url: str = "about:blank"
    title: str = "New Tab"
    is_loading: bool = False
    created_at: datetime = field(default_factory=utc_now)


class BrowserSession:
    """Track one isolated Chromium browser instance, its context, and bounded tab collection."""

    def __init__(
        self,
        *,
        session_id: UUID,
        session_name: str,
        headless: bool,
        browser: Any,
        isolated_context: IsolatedBrowserContext,
        max_pages: int = 6,
    ) -> None:
        now = utc_now()
        self.session_id = session_id
        self.session_name = session_name
        self.browser_type = "chromium"
        self.headless = headless
        self.browser = browser
        self.isolated_context = isolated_context
        self.max_pages = max_pages
        self.status = "active"
        self.created_at = now
        self.last_activity_at = now
        self.closed_at: datetime | None = None
        self.pages: dict[str, ManagedPage] = {}
        self.active_page_id: str | None = None
        self._page_seq = 0

    def touch(self) -> None:
        self.last_activity_at = utc_now()

    def mark_disconnected(self) -> None:
        if self.status not in {"closed", "failed"}:
            self.status = "disconnected"
            self.touch()

    def mark_closed(self) -> None:
        self.status = "closed"
        self.closed_at = utc_now()
        self.last_activity_at = self.closed_at
        self.pages.clear()
        self.active_page_id = None

    def register_page(self, raw_page: Any) -> ManagedPage:
        if len(self.pages) >= self.max_pages:
            raise BrowserAutomationError(
                BrowserErrorCode.SESSION_LIMIT_REACHED,
                f"Maximum tabs per session ({self.max_pages}) reached.",
                details={"session_id": str(self.session_id), "max_pages": self.max_pages},
            )
        self._page_seq += 1
        page_id = f"page_{self._page_seq}"
        managed = ManagedPage(page_id=page_id, page=raw_page)
        self.pages[page_id] = managed
        self.active_page_id = page_id
        self.touch()
        return managed

    def get_page(self, page_id: str | None = None) -> ManagedPage:
        if self.status == "disconnected":
            raise BrowserAutomationError(
                BrowserErrorCode.SESSION_DISCONNECTED,
                f"Browser session '{self.session_id}' has disconnected.",
                details={"session_id": str(self.session_id)},
            )
        if self.status in {"closed", "failed"}:
            raise BrowserAutomationError(
                BrowserErrorCode.BROWSER_UNAVAILABLE,
                f"Browser session '{self.session_id}' is '{self.status}'.",
                details={"session_id": str(self.session_id)},
            )
        resolved_id = page_id or self.active_page_id
        if not resolved_id or resolved_id not in self.pages:
            raise BrowserAutomationError(
                BrowserErrorCode.PAGE_NOT_FOUND,
                f"Browser page '{resolved_id or 'none'}' was not found in session.",
                details={"session_id": str(self.session_id), "page_id": resolved_id},
            )
        managed = self.pages[resolved_id]
        try:
            if getattr(managed.page, "is_closed", lambda: False)():
                del self.pages[resolved_id]
                if self.active_page_id == resolved_id:
                    self.active_page_id = next(iter(self.pages.keys()), None)
                raise BrowserAutomationError(
                    BrowserErrorCode.PAGE_NOT_FOUND,
                    f"Page '{resolved_id}' was closed unexpectedly.",
                )
        except BrowserAutomationError:
            raise
        except Exception as exc:  # noqa: BLE001 - best-effort is_closed query
            logger.debug("Ignoring is_closed check failure on %s: %s", resolved_id, type(exc).__name__)
        return managed

    def remove_page(self, page_id: str) -> None:
        self.pages.pop(page_id, None)
        if self.active_page_id == page_id:
            self.active_page_id = next(reversed(list(self.pages.keys())), None)
        self.touch()

    def to_response(self) -> BrowserSessionResponse:
        page_items = [
            BrowserPageInfo(
                page_id=p.page_id,
                url=sanitize_url_for_display(p.url),
                title=p.title[:300],
                is_active=(p.page_id == self.active_page_id),
                is_loading=p.is_loading,
                created_at=p.created_at,
            )
            for p in self.pages.values()
        ]
        return BrowserSessionResponse(
            session_id=self.session_id,
            session_name=self.session_name,
            browser_type="chromium",
            headless=self.headless,
            status=self.status,  # type: ignore[arg-type]
            active_page_id=self.active_page_id,
            page_count=len(page_items),
            pages=page_items,
            created_at=self.created_at,
            last_activity_at=self.last_activity_at,
            closed_at=self.closed_at,
        )
