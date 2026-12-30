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
from app.ai.orchestration import AIOrchestrator
from app.ai.orchestration.model_router import ModelRouter
from app.ai.orchestration.plan_validator import PlanValidator
from app.automation.engine import AutomationEngine
from app.core.config import Settings, get_settings
from app.core.exceptions import DatabaseInitializationError
from app.core.logging import configure_logging
from app.database.initialization import initialize_database
from app.database.session import dispose_engine, session_scope
from app.events.event_manager import EventManager
from app.integrations import (
    IntegrationManager,
    IntegrationService,
    register_default_integrations,
)
from app.memory import MemoryManager, MemoryService
from app.memory.schemas import MemoryExtractionRequest
from app.scheduling import NaturalLanguageSchedulePlanner, SchedulerManager
from app.security.credential_manager import (
    CredentialManager,
    InMemoryCredentialStore,
    WindowsDPAPICredentialStore,
)
from app.security.permission_manager import PermissionManager
from app.security.policy_engine import PolicyEngine
from app.services.orchestration_ports import (
    MemoryContextPortAdapter,
    PermissionSecurityEvaluator,
    RegistryToolCatalogAdapter,
    WorkflowContextPortAdapter,
)
from app.tools.browser.browser_manager import BrowserManager
from app.tools.registry import build_default_tool_registry
from app.utils.datetime_utils import utc_now
from app.utils.path_utils import ensure_storage_structure
from app.workflow_intelligence import WorkflowAnalyzer

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize storage, logging, migrations, tool registry, and event bus."""
    settings: Settings = getattr(app.state, "settings", None) or get_settings()
    app.state.settings = settings
    app.state.started_at = utc_now()

    try:
        ensure_storage_structure(settings.resolved_storage_dir)
    except OSError as exc:
        msg = (
            "PAB_STARTUP_ERROR: Local storage directory is inaccessible "
            f"({exc.__class__.__name__}). Verify folder permissions or STORAGE_DIR."
        )
        print(msg, file=sys.stderr, flush=True)
        raise

    configure_logging(
        log_level=settings.log_level,
        log_file=settings.resolved_log_file,
        max_bytes=settings.log_max_bytes,
        backup_count=settings.log_backup_count,
    )
    try:
        initialize_database(settings)
    except DatabaseInitializationError as exc:
        msg = f"PAB_STARTUP_ERROR: {exc.message}"
        logger.critical(msg)
        print(msg, file=sys.stderr, flush=True)
        raise

    event_manager: EventManager = getattr(app.state, "event_manager", None) or EventManager()
    event_manager.set_event_loop(asyncio.get_running_loop())
    app.state.event_manager = event_manager

    browser_manager: BrowserManager = getattr(app.state, "browser_manager", None) or BrowserManager(
        settings=settings,
        event_manager=event_manager,
    )
    app.state.browser_manager = browser_manager

    if getattr(app.state, "credential_manager", None) is None:
        store = (
            WindowsDPAPICredentialStore(settings.resolved_credentials_vault_path)
            if sys.platform == "win32" and settings.app_env != "test"
            else InMemoryCredentialStore()
        )
        app.state.credential_manager = CredentialManager(store)

    integration_manager = getattr(app.state, "integration_manager", None)
    if integration_manager is None:
        integration_manager = IntegrationManager(
            settings=settings,
            credential_manager=app.state.credential_manager,
            event_manager=event_manager,
        )
        register_default_integrations(integration_manager)
    app.state.integration_manager = integration_manager
    app.state.integration_service = getattr(app.state, "integration_service", None) or IntegrationService(
        manager=integration_manager
    )

    tool_registry = getattr(app.state, "tool_registry", None) or build_default_tool_registry(
        browser_manager=browser_manager,
        integration_manager=integration_manager,
    )
    with session_scope() as db:
        tool_registry.sync_to_database(db)
    app.state.tool_registry = tool_registry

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

    permission_manager = getattr(app.state, "permission_manager", None) or PermissionManager(
        policy_engine=PolicyEngine(
            require_approval_for_high_risk=settings.require_approval_for_high_risk,
            allowed_local_hosts=settings.browser_allowed_local_hosts,
            allow_visible_browser_mode=settings.browser_allow_visible_mode,
        )
    )
    app.state.permission_manager = permission_manager

    tool_catalog_adapter = RegistryToolCatalogAdapter(tool_registry)
    security_eval_adapter = PermissionSecurityEvaluator(permission_manager)
    plan_validator = PlanValidator(
        tool_catalog=tool_catalog_adapter,
        security_evaluator=security_eval_adapter,
        allowed_roots=settings.resolved_allowed_filesystem_roots,
    )

    memory_manager = getattr(app.state, "memory_manager", None) or MemoryManager(
        settings=settings,
        event_manager=event_manager,
    )
    app.state.memory_manager = memory_manager
    app.state.memory_service = getattr(app.state, "memory_service", None) or MemoryService(
        memory_manager
    )
    with session_scope() as db:
        purged = memory_manager.cleanup_expired_memories(db)
        if purged:
            logger.info("Purged %d expired temporary memory record(s) during startup", purged)

    workflow_analyzer = getattr(app.state, "workflow_analyzer", None) or WorkflowAnalyzer(
        settings=settings,
        plan_validator=plan_validator,
        event_manager=event_manager,
    )
    app.state.workflow_analyzer = workflow_analyzer

    ai_orchestrator = getattr(app.state, "ai_orchestrator", None) or AIOrchestrator(
        provider_manager=ai_manager,
        tool_catalog=tool_catalog_adapter,
        security_evaluator=security_eval_adapter,
        settings=settings,
        event_manager=event_manager,
        memory_port=MemoryContextPortAdapter(memory_manager),
        workflow_port=WorkflowContextPortAdapter(workflow_analyzer),
    )
    app.state.ai_orchestrator = ai_orchestrator

    automation_engine = getattr(app.state, "automation_engine", None) or AutomationEngine(
        tool_registry=tool_registry,
        permission_manager=permission_manager,
        settings=settings,
        event_manager=event_manager,
    )

    def _on_execution_terminal(db_sess: object, terminal_exec: object) -> None:
        from sqlalchemy.orm import Session as SASession

        from app.models.automation_execution import AutomationExecution

        if isinstance(db_sess, SASession) and isinstance(terminal_exec, AutomationExecution):
            workflow_analyzer.analyze_recent_executions(db_sess)
            if memory_manager.get_effective_settings(db_sess).enabled:
                memory_manager.extract_candidates(
                    db_sess,
                    MemoryExtractionRequest(execution_id=terminal_exec.id),
                    respect_auto_extract_flag=True,
                )

    automation_engine.register_terminal_hook(_on_execution_terminal)

    with session_scope() as db:
        recovered = automation_engine.recover_interrupted_executions(db)
        if recovered:
            logger.warning(
                "Recovered %d interrupted execution(s) during startup",
                len(recovered),
            )
    app.state.automation_engine = automation_engine

    scheduler_manager = getattr(app.state, "scheduler_manager", None) or SchedulerManager(
        automation_engine=automation_engine,
        settings=settings,
        tool_registry=tool_registry,
        permission_manager=permission_manager,
        allowed_roots=settings.resolved_allowed_filesystem_roots,
        event_manager=event_manager,
    )
    app.state.scheduler_manager = scheduler_manager

    schedule_planner = getattr(
        app.state, "schedule_planner", None
    ) or NaturalLanguageSchedulePlanner(
        orchestrator=app.state.ai_orchestrator,
        model_router=ModelRouter(ai_manager, event_manager=event_manager),
        trigger_manager=scheduler_manager.trigger_manager,
        validator=scheduler_manager.validator,
    )
    app.state.schedule_planner = schedule_planner

    scheduler_manager.start(loop=asyncio.get_running_loop())

    logger.info(
        "%s v%s started in %s mode",
        settings.app_name,
        settings.app_version,
        settings.app_env,
    )
    try:
        yield
    finally:
        scheduler_manager.shutdown()
        browser_manager.shutdown_all()
        event_manager.set_event_loop(None)
        dispose_engine()
        logger.info("%s shut down cleanly", settings.app_name)
