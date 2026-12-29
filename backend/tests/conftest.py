"""Shared pytest fixtures for isolated backend configuration, DB sessions, and API client."""

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.initialization import initialize_database
from app.database.session import dispose_engine, get_session_factory
from app.main import create_app


def _close_root_handlers() -> None:
    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        handler.close()


@pytest.fixture()
def isolated_settings(tmp_path: Path) -> Iterator[Settings]:
    """Provide isolated Settings backed by a temporary storage directory."""
    get_settings.cache_clear()
    storage_root = tmp_path / "storage"
    settings = Settings(
        app_env="test",
        debug=False,
        storage_dir=storage_root,
        database_url=f"sqlite:///{(storage_root / 'database' / 'test.db').as_posix()}",
        auto_run_migrations=True,
    )
    yield settings
    dispose_engine()
    _close_root_handlers()
    get_settings.cache_clear()


@pytest.fixture()
def db_session(isolated_settings: Settings) -> Iterator[Session]:
    """Provide an isolated migrated SQLite session for unit and integration tests."""
    initialize_database(isolated_settings)
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def api_client(isolated_settings: Settings) -> Iterator[TestClient]:
    """Provide a FastAPI TestClient running full startup and shutdown lifespan."""
    application = create_app(settings=isolated_settings)
    with TestClient(application) as client:
        yield client
