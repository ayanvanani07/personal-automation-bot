"""Thread-safe active browser session registry with session limits and DB metadata sync."""

import threading
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import BrowserErrorCode
from app.models.browser_session import BrowserSessionRecord
from app.tools.browser.browser_security import sanitize_url_for_display
from app.tools.browser.browser_session import BrowserSession
from app.tools.browser.exceptions import BrowserAutomationError
from app.utils.datetime_utils import utc_now


class BrowserRegistry:
    """Track live BrowserSession instances, enforce capacity limits, and persist safe metadata."""

    def __init__(self, *, max_sessions: int = 3) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[UUID, BrowserSession] = {}
        self._max_sessions = max_sessions

    def active_count(self) -> int:
        with self._lock:
            return sum(1 for s in self._sessions.values() if s.status == "active")

    def ensure_capacity(self) -> None:
        with self._lock:
            if self.active_count() >= self._max_sessions:
                raise BrowserAutomationError(
                    BrowserErrorCode.SESSION_LIMIT_REACHED,
                    f"Maximum active browser sessions ({self._max_sessions}) reached.",
                    details={"max_sessions": self._max_sessions},
                )

    def add(self, session: BrowserSession) -> None:
        with self._lock:
            self._sessions[session.session_id] = session

    def get(self, session_id: UUID, *, allow_disconnected: bool = False) -> BrowserSession:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise BrowserAutomationError(
                    BrowserErrorCode.SESSION_NOT_FOUND,
                    f"Browser session '{session_id}' was not found.",
                    details={"session_id": str(session_id)},
                )
            if session.status == "disconnected" and not allow_disconnected:
                raise BrowserAutomationError(
                    BrowserErrorCode.SESSION_DISCONNECTED,
                    f"Browser session '{session_id}' has disconnected.",
                    details={"session_id": str(session_id)},
                )
            return session

    def list_sessions(self) -> list[BrowserSession]:
        with self._lock:
            return sorted(
                self._sessions.values(),
                key=lambda s: s.created_at,
                reverse=True,
            )

    def find_idle_sessions(self, idle_seconds: float) -> list[BrowserSession]:
        cutoff = utc_now() - timedelta(seconds=idle_seconds)
        with self._lock:
            return [
                s
                for s in self._sessions.values()
                if s.status == "active" and s.last_activity_at < cutoff
            ]

    def remove(self, session_id: UUID) -> BrowserSession | None:
        with self._lock:
            return self._sessions.pop(session_id, None)

    def persist_session(self, db: Session | None, session: BrowserSession) -> None:
        """Persist non-sensitive session status without cookies or auth tokens."""
        if db is None:
            return
        active_page = session.pages.get(session.active_page_id or "")
        safe_url = sanitize_url_for_display(active_page.url) if active_page else None
        safe_title = active_page.title[:300] if active_page else None

        row = db.scalar(
            select(BrowserSessionRecord).where(BrowserSessionRecord.id == session.session_id)
        )
        if row is None:
            row = BrowserSessionRecord(
                id=session.session_id,
                session_name=session.session_name[:150],
                browser_type=session.browser_type,
                headless=session.headless,
                status=session.status,
                active_page_id=session.active_page_id,
                page_count=len(session.pages),
                last_url=safe_url,
                page_title=safe_title,
                last_activity_at=session.last_activity_at,
                closed_at=session.closed_at,
            )
            db.add(row)
        else:
            row.status = session.status
            row.active_page_id = session.active_page_id
            row.page_count = len(session.pages)
            row.last_url = safe_url
            row.page_title = safe_title
            row.last_activity_at = session.last_activity_at
            row.closed_at = session.closed_at
        db.commit()
