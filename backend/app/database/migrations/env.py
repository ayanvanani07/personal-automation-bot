"""Alembic migration environment connected to SQLAlchemy Base metadata."""

from logging.config import fileConfig
from pathlib import Path
from typing import Any, Literal

from alembic import context
from sqlalchemy import engine_from_config, event, pool
from sqlalchemy.engine import make_url

import app.models  # noqa: F401 - register all ORM models on Base.metadata
from app.core.config import get_settings
from app.database.base import Base, UTCDateTime
from app.database.session import configure_sqlite_connection
from app.utils.path_utils import ensure_directory

config = context.config

if (
    config.config_file_name is not None
    and Path(config.config_file_name).is_file()
    and not config.attributes.get("skip_logging_config")
):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _resolve_database_url() -> str:
    x_args = context.get_x_argument(as_dictionary=True)
    if x_args.get("db_url"):
        return str(x_args["db_url"]).strip()

    configured_url = config.get_main_option("sqlalchemy.url")
    if configured_url and configured_url.strip():
        return configured_url.strip()

    return get_settings().resolved_database_url


def _ensure_sqlite_dir(database_url: str) -> None:
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite" and url.database and url.database != ":memory:":
        ensure_directory(Path(url.database).expanduser().resolve().parent)


def _render_item(type_: str, obj: Any, _autogen_context: Any) -> str | Literal[False]:
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = _resolve_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=url.startswith("sqlite"),
        compare_type=True,
        compare_server_default=True,
        render_item=_render_item,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    url = _resolve_database_url()
    _ensure_sqlite_dir(url)

    is_sqlite = url.startswith("sqlite")
    is_memory = ":memory:" in url or "mode=memory" in url

    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = url

    connect_args = {"check_same_thread": False} if is_sqlite else {}
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    if is_sqlite:
        @event.listens_for(connectable, "connect")
        def _on_sqlite_connect(dbapi_connection: Any, _: Any) -> None:
            configure_sqlite_connection(dbapi_connection, is_memory=is_memory)

    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=is_sqlite,
                compare_type=True,
                compare_server_default=True,
                render_item=_render_item,
            )

            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
