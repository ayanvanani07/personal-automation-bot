"""Shared FastAPI request dependencies."""

from collections.abc import Generator

from fastapi import Query, Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.schemas.common import PaginationParams


def get_app_settings(request: Request) -> Settings:
    """Return active Settings bound to the FastAPI app or fallback to cached settings."""
    app_settings: Settings | None = getattr(request.app.state, "settings", None)
    return app_settings or get_settings()


def get_db_session() -> Generator[Session, None, None]:
    """Yield a scoped SQLAlchemy session."""
    yield from get_db()


def get_pagination_params(
    limit: int = Query(default=20, ge=1, le=100, description="Maximum items to return."),
    offset: int = Query(default=0, ge=0, description="Number of items to skip."),
) -> PaginationParams:
    """Parse and validate query pagination parameters."""
    return PaginationParams(limit=limit, offset=offset)
