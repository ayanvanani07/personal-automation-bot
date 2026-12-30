"""FastAPI application factory, WebSocket endpoint, and ASGI entrypoint."""

import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.lifecycle import lifespan
from app.core.logging import request_id_var
from app.events.event_manager import EventManager
from app.events.event_types import EventType, RealtimeEvent

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    expose_docs = not (resolved_settings.app_env == "production" and not resolved_settings.debug)

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        debug=resolved_settings.debug,
        docs_url="/docs" if expose_docs else None,
        redoc_url="/redoc" if expose_docs else None,
        openapi_url="/openapi.json" if expose_docs else None,
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_origin_regex=r"^(https?://(localhost|127\.0\.0\.1)(:\d+)?|app://.*|file://.*)$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def attach_request_correlation(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        incoming_id = request.headers.get("X-Request-ID")
        correlation_id = (
            incoming_id.strip()[:64]
            if incoming_id and incoming_id.strip()
            else str(uuid.uuid4())
        )
        token = request_id_var.set(correlation_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
            elapsed_ms = (time.perf_counter() - started) * 1000
            response.headers["X-Request-ID"] = correlation_id
            logger.info(
                "%s %s -> %s (%.1fms)",
                request.method,
                request.url.path,
                response.status_code,
                elapsed_ms,
            )
            return response
        finally:
            request_id_var.reset(token)

    register_exception_handlers(application)
    application.include_router(api_router, prefix=resolved_settings.api_prefix)

    from app.core.http_security import (
        MAX_WEBSOCKET_MESSAGE_CHARS,
        LocalHostAndBodyLimitMiddleware,
        is_allowed_websocket_origin,
    )

    application.add_middleware(
        LocalHostAndBodyLimitMiddleware,
        configured_api_host=resolved_settings.api_host,
    )

    @application.websocket("/ws")
    async def websocket_events(websocket: WebSocket) -> None:
        origin_header = websocket.headers.get("origin")
        if origin_header is not None and not is_allowed_websocket_origin(
            origin_header,
            resolved_settings.cors_origins,
        ):
            await websocket.close(code=1008, reason="WebSocket Origin not allowed.")
            return

        event_manager: EventManager = application.state.event_manager
        accepted = await event_manager.websocket_manager.connect(websocket)
        if not accepted:
            return
        try:
            connected_event = RealtimeEvent(
                event_type=EventType.CONNECTED,
                payload={
                    "service": resolved_settings.app_name,
                    "version": resolved_settings.app_version,
                },
            )
            await websocket.send_json(connected_event.model_dump(mode="json"))
            while True:
                raw_message = await websocket.receive_text()
                if len(raw_message) > MAX_WEBSOCKET_MESSAGE_CHARS:
                    await websocket.close(code=1009, reason="WebSocket message exceeds maximum size.")
                    break
                if raw_message.strip().lower() == "ping":
                    pong_event = RealtimeEvent(event_type=EventType.PONG)
                    await websocket.send_json(pong_event.model_dump(mode="json"))
        except WebSocketDisconnect:
            pass
        finally:
            event_manager.websocket_manager.disconnect(websocket)

    @application.get("/", tags=["root"])
    def read_root() -> dict[str, str]:
        payload: dict[str, str] = {
            "service": resolved_settings.app_name,
            "version": resolved_settings.app_version,
            "environment": resolved_settings.app_env,
            "health": f"{resolved_settings.api_prefix}/health",
        }
        if expose_docs:
            payload["docs"] = "/docs"
        return payload

    return application


app = create_app()
