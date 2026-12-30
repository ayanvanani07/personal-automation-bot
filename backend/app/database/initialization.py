"""Database bootstrap and Alembic migration orchestration."""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import Engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

import app.models  # noqa: F401 - ensure Base.metadata includes all ORM models
from app.core.config import Settings
from app.core.exceptions import DatabaseInitializationError
from app.database.backup_manager import (
    copy_sqlite_file,
    create_sqlite_backup,
    find_latest_healthy_backup,
    get_sqlite_file_from_url,
    quarantine_corrupted_database,
    record_recovery_event,
    verify_sqlite_integrity,
)
from app.database.base import Base
from app.database.session import (
    configure_engine,
    dispose_engine,
    verify_database_connection,
)
from app.utils.path_utils import ensure_directory, get_resource_path

logger = logging.getLogger(__name__)


def _ensure_sqlite_parent_directory(database_url: str) -> None:
    """Create the parent folder for file-backed SQLite databases."""
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite" and url.database and url.database != ":memory:":
        db_path = Path(url.database).expanduser()
        ensure_directory(db_path.resolve().parent)


def build_alembic_config(database_url: str) -> Config:
    """Create an Alembic Config bound to the packaged or dev migrations and target DB URL."""
    alembic_ini_path = get_resource_path("alembic.ini")
    bundled_migrations = get_resource_path("app/database/migrations")
    migrations_dir = (
        bundled_migrations
        if bundled_migrations.is_dir()
        else Path(__file__).resolve().parent / "migrations"
    )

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


def _has_pending_migrations(engine: Engine, cfg: Config) -> bool:
    script = ScriptDirectory.from_config(cfg)
    head_revs = set(script.get_heads())
    with engine.connect() as conn:
        context = MigrationContext.configure(conn)
        current_heads = set(context.get_current_heads())
    return current_heads != head_revs


def _recover_corrupted_sqlite_if_needed(settings: Settings, database_url: str) -> None:
    """Detect and quarantine corrupted SQLite databases before migration or engine binding."""
    db_path = get_sqlite_file_from_url(database_url)
    if db_path is None or not db_path.exists() or db_path.stat().st_size == 0:
        return

    ok, details = verify_sqlite_integrity(db_path)
    if ok:
        return

    dispose_engine()
    backups_dir = settings.resolved_storage_dir / "backups"
    quarantined = quarantine_corrupted_database(db_path, backups_dir)
    healthy = find_latest_healthy_backup(backups_dir)
    if healthy is not None:
        copy_sqlite_file(healthy, db_path)
        logger.warning(
            "Recovered corrupted SQLite database from backup '%s'.",
            healthy.name,
        )
        record_recovery_event(
            {
                "status": "restored_from_backup",
                "quarantined_file": quarantined.name,
                "restored_from": healthy.name,
                "integrity_errors": details[:5],
            }
        )
    else:
        record_recovery_event(
            {
                "status": "reinitialized_after_quarantine",
                "quarantined_file": quarantined.name,
                "restored_from": None,
                "integrity_errors": details[:5],
            }
        )


def run_migrations(settings: Settings, *, engine: Engine | None = None) -> None:
    """Create automatic pre-migration backup when upgrading an existing DB and migrate to head."""
    database_url = settings.resolved_database_url
    cfg = build_alembic_config(database_url)
    created_backup_name: str | None = None
    if engine is not None:
        _prepare_pre_alembic_database(engine, cfg)
        db_path = get_sqlite_file_from_url(database_url)
        if db_path is not None and db_path.exists() and db_path.stat().st_size > 0:
            existing_tables = inspect(engine).get_table_names()
            if existing_tables and _has_pending_migrations(engine, cfg):
                backups_dir = settings.resolved_storage_dir / "backups"
                backup = create_sqlite_backup(
                    db_path,
                    backups_dir,
                    reason="pre_migration",
                    verify=True,
                )
                created_backup_name = backup.filename
                logger.info("Created automatic pre-migration backup '%s'.", created_backup_name)
    try:
        command.upgrade(cfg, "head")
    except (CommandError, SQLAlchemyError, OSError) as exc:
        logger.critical(
            "Database migration failed (%s). Pre-migration backup: %s",
            exc.__class__.__name__,
            created_backup_name or "none",
        )
        raise DatabaseInitializationError(
            "Database migration failed. Restore from pre-migration backup or inspect logs/app.log.",
            details={
                "reason": exc.__class__.__name__,
                "pre_migration_backup": created_backup_name,
            },
        ) from exc


def initialize_database(settings: Settings) -> Engine:
    """Initialize SQLAlchemy engine, recover corruption if needed, migrate, and verify."""
    database_url = settings.resolved_database_url
    try:
        record_recovery_event(None)
        _ensure_sqlite_parent_directory(database_url)
        _recover_corrupted_sqlite_if_needed(settings, database_url)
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
