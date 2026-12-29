"""Shared FastAPI request dependencies."""

from collections.abc import Generator

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.session import get_db


def get_app_settings(request: Request) -> Settings:
    """Return active Settings bound to the FastAPI app or fallback to cached settings."""
    app_settings: Settings | None = getattr(request.app.state, "settings", None)
    return app_settings or get_settings()


def get_db_session() -> Generator[Session, None, None]:
    """Yield a scoped SQLAlchemy session."""
    yield from get_db()
