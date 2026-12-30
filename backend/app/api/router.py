"""Root API v1 router wiring security, tools, events, AI providers, and persistence routes."""

from fastapi import APIRouter

from app.api.routes import (
    ai,
    approvals,
    browser,
    conversations,
    executions,
    health,
    integrations,
    logs,
    memory,
    scheduler,
    settings,
    system,
    tasks,
    tools,
    windows,
    workflow_intelligence,
)

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(system.router, prefix="/system", tags=["system"])
api_router.include_router(settings.router, prefix="/settings", tags=["settings"])
api_router.include_router(conversations.router, prefix="/conversations", tags=["conversations"])
api_router.include_router(tasks.router, prefix="/tasks", tags=["tasks"])
api_router.include_router(approvals.router, prefix="/approvals", tags=["approvals"])
api_router.include_router(tools.router, prefix="/tools", tags=["tools"])
api_router.include_router(logs.router, prefix="/logs", tags=["logs"])
api_router.include_router(ai.router, prefix="/ai", tags=["ai"])
api_router.include_router(executions.router, prefix="/executions", tags=["executions"])
api_router.include_router(windows.router, prefix="/windows", tags=["windows"])
api_router.include_router(browser.router, prefix="/browser", tags=["browser"])
api_router.include_router(scheduler.router, prefix="/schedules", tags=["schedules"])
api_router.include_router(integrations.router, prefix="/integrations", tags=["integrations"])
api_router.include_router(memory.router, prefix="/memory", tags=["memory"])
api_router.include_router(
    workflow_intelligence.router,
    prefix="/workflow-intelligence",
    tags=["workflow-intelligence"],
)
