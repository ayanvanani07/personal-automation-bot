"""Root API v1 router wiring Phase 1 foundation endpoints."""

from fastapi import APIRouter

from app.api.routes import health, system

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(system.router, prefix="/system", tags=["system"])
