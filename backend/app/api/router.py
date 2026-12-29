"""Root API v1 router wiring Phase 2 persistence and foundation endpoints."""

from fastapi import APIRouter

from app.api.routes import conversations, health, settings, system, tasks

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(system.router, prefix="/system", tags=["system"])
api_router.include_router(settings.router, prefix="/settings", tags=["settings"])
api_router.include_router(conversations.router, prefix="/conversations", tags=["conversations"])
api_router.include_router(tasks.router, prefix="/tasks", tags=["tasks"])
