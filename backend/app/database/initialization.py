"""Database bootstrap and Alembic migration orchestration."""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

import app.models  # noqa: F401 - ensure Base.metadata includes all ORM models
from app.core.config import Settings
from app.core.exceptions import DatabaseInitializationError
from app.database.base import Base
from app.database.session import configure_engine, verify_database_connection
from app.utils.path_utils import ensure_directory, get_backend_root

logger = logging.getLogger(__name__)


def _ensure_sqlite_parent_directory(database_url: str) -> None:
    """Create the parent folder for file-backed SQLite databases."""
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite" and url.database and url.database != ":memory:":
        db_path = Path(url.database).expanduser()
        ensure_directory(db_path.resolve().parent)


def build_alembic_config(database_url: str) -> Config:
    """Create an Alembic Config bound to the repository migrations and target DB URL."""
    alembic_ini_path = get_backend_root() / "alembic.ini"
    migrations_dir = Path(__file__).resolve().parent / "migrations"

    cfg = Config(str(alembic_ini_path))
    cfg.set_main_option("script_location", migrations_dir.as_posix())
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    cfg.attributes["skip_logging_config"] = True
    return cfg


def _get_initial_revision_id(cfg: Config) -> str | None:
    """Return the root (base) Alembic revision identifier, if migrations exist."""
    script_dir = ScriptDirectory.from_config(cfg)
    bases = script_dir.get_bases()
    return bases[0] if bases else None


def _prepare_pre_alembic_database(engine: Engine, cfg: Config) -> None:
    """Safely bridge an existing pre-Alembic database without dropping or recreating it."""
    existing_tables = set(inspect(engine).get_table_names())
    if "alembic_version" in existing_tables:
        return

    model_tables = set(Base.metadata.tables.keys())
    overlapping_tables = existing_tables & model_tables
    if not overlapping_tables:
        # Either a brand new DB or an empty Phase 1 DB with zero schema tables.
        return

    missing_tables = model_tables - existing_tables
    if missing_tables:
        logger.info(
            "Pre-Alembic database detected; creating %d missing table(s) before stamping.",
            len(missing_tables),
        )
        Base.metadata.create_all(
            bind=engine,
            tables=[Base.metadata.tables[name] for name in sorted(missing_tables)],
        )

    approval_cols = {col["name"] for col in inspect(engine).get_columns("approvals")}
    if "consumed_at" in approval_cols:
        target_stamp = "head"
    else:
        target_stamp = _get_initial_revision_id(cfg) or "head"

    logger.info("Stamping pre-Alembic database at revision %s.", target_stamp)
    command.stamp(cfg, target_stamp)


def run_migrations(settings: Settings, *, engine: Engine | None = None) -> None:
    """Upgrade the target database safely to the latest Alembic head revision."""
    database_url = settings.resolved_database_url
    cfg = build_alembic_config(database_url)
    if engine is not None:
        _prepare_pre_alembic_database(engine, cfg)
    command.upgrade(cfg, "head")


def initialize_database(settings: Settings) -> Engine:
    """Initialize SQLAlchemy engine, run migrations if enabled, and verify connectivity."""
    database_url = settings.resolved_database_url
    try:
        _ensure_sqlite_parent_directory(database_url)
        engine = configure_engine(database_url, echo=settings.debug)
        verify_database_connection(engine)
        if settings.auto_run_migrations:
            run_migrations(settings, engine=engine)
            verify_database_connection(engine)
        logger.info("Database initialized and migrated (%s)", engine.dialect.name)
        return engine
    except SQLAlchemyError as exc:
        raise DatabaseInitializationError(
            "Failed to initialize database.",
            details={"reason": exc.__class__.__name__},
        ) from exc
    except OSError as exc:
        raise DatabaseInitializationError(
            "Failed to prepare database storage directory.",
            details={"reason": str(exc)},
        ) from exc
