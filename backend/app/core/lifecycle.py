"""FastAPI application lifespan management."""

import asyncio
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.ai import (
    AIProviderFactory,
    AIProviderManager,
    build_default_ai_provider_registry,
)
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.database.initialization import initialize_database
from app.database.session import dispose_engine, session_scope
from app.events.event_manager import EventManager
from app.security.credential_manager import (
    CredentialManager,
    InMemoryCredentialStore,
    WindowsDPAPICredentialStore,
)
from app.tools.registry import build_default_tool_registry
from app.utils.datetime_utils import utc_now
from app.utils.path_utils import ensure_storage_structure

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize storage, logging, migrations, tool registry, and event bus."""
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

    event_manager: EventManager = getattr(app.state, "event_manager", None) or EventManager()
    event_manager.set_event_loop(asyncio.get_running_loop())
    app.state.event_manager = event_manager

    tool_registry = getattr(app.state, "tool_registry", None) or build_default_tool_registry()
    with session_scope() as db:
        tool_registry.sync_to_database(db)
    app.state.tool_registry = tool_registry

    if getattr(app.state, "credential_manager", None) is None:
        store = (
            WindowsDPAPICredentialStore(settings.resolved_credentials_vault_path)
            if sys.platform == "win32" and settings.app_env != "test"
            else InMemoryCredentialStore()
        )
        app.state.credential_manager = CredentialManager(store)

    ai_manager = getattr(app.state, "ai_provider_manager", None)
    if ai_manager is None:
        ai_registry = build_default_ai_provider_registry()
        ai_factory = AIProviderFactory(
            registry=ai_registry,
            settings=settings,
            credential_manager=app.state.credential_manager,
        )
        ai_manager = AIProviderManager(registry=ai_registry, factory=ai_factory)
    with session_scope() as db:
        ai_manager.sync_providers_to_db(db)
    app.state.ai_provider_manager = ai_manager

    logger.info(
        "%s v%s started in %s mode",
        settings.app_name,
        settings.app_version,
        settings.app_env,
    )
    try:
        yield
    finally:
        event_manager.set_event_loop(None)
        dispose_engine()
        logger.info("%s shut down cleanly", settings.app_name)
