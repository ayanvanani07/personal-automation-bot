"""Integration tests for SQLite initialization and pragmas."""

import pytest
from sqlalchemy import text

from app.core.config import Settings
from app.database.initialization import initialize_database
from app.database.session import get_db, is_database_connected


@pytest.mark.integration
def test_sqlite_initialization_creates_file_and_enables_pragmas(
    isolated_settings: Settings,
) -> None:
    engine = initialize_database(isolated_settings)

    assert isolated_settings.resolved_storage_dir.joinpath("database", "test.db").is_file()
    assert is_database_connected() is True

    with engine.connect() as connection:
        fk_enabled = connection.execute(text("PRAGMA foreign_keys")).scalar_one()
        journal_mode = connection.execute(text("PRAGMA journal_mode")).scalar_one()

    assert fk_enabled == 1
    assert str(journal_mode).lower() == "wal"


@pytest.mark.integration
def test_get_db_yields_working_session(isolated_settings: Settings) -> None:
    initialize_database(isolated_settings)

    session_gen = get_db()
    session = next(session_gen)
    try:
        result = session.execute(text("SELECT 1")).scalar_one()
        assert result == 1
    finally:
        session_gen.close()
