"""System runtime diagnostics endpoint."""

import platform
import sys
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import get_app_settings
from app.core.config import Settings
from app.database.session import get_engine, is_database_connected
from app.schemas.common import SystemStatusResponse
from app.utils.datetime_utils import utc_now

router = APIRouter()


@router.get("/status", response_model=SystemStatusResponse, summary="System runtime status")
def get_system_status(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> SystemStatusResponse:
    """Return non-sensitive runtime diagnostics for the desktop dashboard."""
    now = utc_now()
    started_at = getattr(request.app.state, "started_at", now)
    uptime_seconds = max(0.0, (now - started_at).total_seconds())

    db_connected = is_database_connected()
    dialect = "sqlite"
    try:
        dialect = get_engine().dialect.name
    except RuntimeError:
        pass

    return SystemStatusResponse(
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        api_prefix=settings.api_prefix,
        python_version=sys.version.split()[0],
        platform=platform.platform(),
        database_dialect=dialect,
        database_connected=db_connected,
        uptime_seconds=round(uptime_seconds, 2),
        timestamp=now,
    )
