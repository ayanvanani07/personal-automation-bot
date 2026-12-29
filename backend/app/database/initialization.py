"""Database bootstrap and SQLite verification logic."""

import logging
from pathlib import Path

from sqlalchemy import Engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.exceptions import DatabaseInitializationError
from app.database.base import Base
from app.database.session import configure_engine, verify_database_connection
from app.utils.path_utils import ensure_directory

logger = logging.getLogger(__name__)


def _ensure_sqlite_parent_directory(database_url: str) -> None:
    """Create the parent folder for file-backed SQLite databases."""
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite" and url.database and url.database != ":memory:":
        db_path = Path(url.database).expanduser()
        ensure_directory(db_path.resolve().parent)


def initialize_database(settings: Settings) -> Engine:
    """Initialize SQLAlchemy engine, create registered tables, and verify SQLite access."""
    database_url = settings.resolved_database_url
    try:
        _ensure_sqlite_parent_directory(database_url)
        engine = configure_engine(database_url, echo=settings.debug)
        Base.metadata.create_all(bind=engine)
        verify_database_connection(engine)
        logger.info("SQLite database initialized (%s)", engine.dialect.name)
        return engine
    except SQLAlchemyError as exc:
        raise DatabaseInitializationError(
            "Failed to initialize SQLite database.",
            details={"reason": str(exc)},
        ) from exc
    except OSError as exc:
        raise DatabaseInitializationError(
            "Failed to prepare database storage directory.",
            details={"reason": str(exc)},
        ) from exc
