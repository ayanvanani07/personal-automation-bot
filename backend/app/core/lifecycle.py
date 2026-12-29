"""FastAPI application lifespan management."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.database.initialization import initialize_database
from app.database.session import dispose_engine
from app.utils.datetime_utils import utc_now
from app.utils.path_utils import ensure_storage_structure

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize storage, logging, and SQLite on startup and dispose cleanly on shutdown."""
    settings: Settings = getattr(app.state, "settings", None) or get_settings()
    app.state.settings = settings
    app.state.started_at = utc_now()

    ensure_storage_structure(settings.resolved_storage_dir)
    configure_logging(
        log_level=settings.log_level,
        log_file=settings.resolved_log_file,
        max_bytes=settings.log_max_bytes,
        backup_count=settings.log_backup_count,
    )
    initialize_database(settings)

    logger.info(
        "%s v%s started in %s mode",
        settings.app_name,
        settings.app_version,
        settings.app_env,
    )
    try:
        yield
    finally:
        dispose_engine()
        logger.info("%s shut down cleanly", settings.app_name)
