"""ORM model persisting sanitized browser session lifecycle metadata (zero secrets/cookies)."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin
from app.utils.datetime_utils import utc_now


class BrowserSessionRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Managed Chromium browser session record (never persists cookies, tokens, or DOM secrets)."""

    __tablename__ = "browser_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('creating', 'active', 'disconnected', 'closed', 'failed')",
            name="status_valid",
        ),
        CheckConstraint(
            "browser_type IN ('chromium')",
            name="browser_type_valid",
        ),
    )

    session_name: Mapped[str] = mapped_column(String(150), nullable=False)
    browser_type: Mapped[str] = mapped_column(String(32), nullable=False, default="chromium")
    headless: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="creating", index=True)
    active_page_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    page_title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_activity_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=utc_now,
    )
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
