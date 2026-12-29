"""Health check endpoint."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.api.dependencies import get_app_settings
from app.core.config import Settings
from app.database.session import is_database_connected
from app.schemas.common import HealthResponse
from app.utils.datetime_utils import utc_now

router = APIRouter()


@router.get("/health", response_model=HealthResponse, summary="Service health check")
def get_health(
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> HealthResponse:
    """Return service health and database connectivity status."""
    db_connected = is_database_connected()
    if not db_connected:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status="ok" if db_connected else "degraded",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        database="connected" if db_connected else "disconnected",
        timestamp=utc_now(),
    )
