"""SQLAlchemy engine and session management configured for local SQLite."""

import logging
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

logger = logging.getLogger(__name__)

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def configure_sqlite_connection(dbapi_connection: Any, *, is_memory: bool = False) -> None:
    """Apply SQLite safety and concurrency PRAGMAs on connect."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")
    if not is_memory:
        cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


def configure_engine(database_url: str, *, echo: bool = False) -> Engine:
    """Create or replace the active SQLAlchemy engine and session factory."""
    global _engine, _session_factory

    dispose_engine()

    is_sqlite = database_url.startswith("sqlite")
    connect_args: dict[str, Any] = {"check_same_thread": False} if is_sqlite else {}

    engine = create_engine(
        database_url,
        echo=echo,
        connect_args=connect_args,
        pool_pre_ping=True,
    )

    if is_sqlite:
        is_memory = ":memory:" in database_url or "mode=memory" in database_url

        @event.listens_for(engine, "connect")
        def _on_sqlite_connect(dbapi_connection: Any, _: Any) -> None:
            configure_sqlite_connection(dbapi_connection, is_memory=is_memory)

    _engine = engine
    _session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    return engine


def get_engine() -> Engine:
    """Return the configured SQLAlchemy engine."""
    if _engine is None:
        raise RuntimeError("Database engine is not initialized. Call initialize_database() first.")
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the configured SQLAlchemy sessionmaker."""
    if _session_factory is None:
        raise RuntimeError(
            "Database session factory is not initialized. Call initialize_database() first."
        )
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    """Yield a transactional SQLAlchemy session with rollback on unhandled errors."""
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """Context manager providing an atomic commit/rollback database session."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def verify_database_connection(engine: Engine | None = None) -> None:
    """Execute a lightweight query to verify database connectivity."""
    active_engine = engine or get_engine()
    with active_engine.connect() as connection:
        connection.execute(text("SELECT 1"))


def is_database_connected() -> bool:
    """Return True if the active database responds to a connectivity check."""
    if _engine is None:
        return False
    try:
        verify_database_connection(_engine)
        return True
    except SQLAlchemyError as exc:
        logger.warning("Database connectivity check failed: %s", exc.__class__.__name__)
        return False


def dispose_engine() -> None:
    """Dispose the active SQLAlchemy engine if initialized."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
        _engine = None
    _session_factory = None
