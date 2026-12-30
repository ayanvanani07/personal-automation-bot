"""HTTP Host header, request payload size, and WebSocket Origin/CSWSH security guards."""

from __future__ import annotations

from urllib.parse import urlparse

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_HTTP_REQUEST_BODY_BYTES = 16 * 1024 * 1024  # 16 MiB bound against memory exhaustion
MAX_WEBSOCKET_MESSAGE_CHARS = 65_536

_DEFAULT_LOCAL_HOSTS: frozenset[str] = frozenset(
    {
        "127.0.0.1",
        "localhost",
        "::1",
        "::ffff:127.0.0.1",
        "testserver",
    }
)


def extract_hostname(host_header: str) -> str:
    """Extract normalized lowercase hostname from an HTTP/WebSocket Host header."""
    cleaned = host_header.strip().lower()
    if not cleaned:
        return ""
    if cleaned.startswith("["):
        end_bracket = cleaned.find("]")
        if end_bracket != -1:
            return cleaned[1:end_bracket]
        return cleaned
    return cleaned.split(":", 1)[0]


def is_allowed_local_host(host_header: str, *, configured_api_host: str = "127.0.0.1") -> bool:
    """Return True if the Host header refers strictly to allowed loopback/test hosts."""
    if not host_header.strip():
        return True
    hostname = extract_hostname(host_header)
    allowed = set(_DEFAULT_LOCAL_HOSTS)
    if configured_api_host.strip():
        allowed.add(extract_hostname(configured_api_host))
    return hostname in allowed


def is_allowed_websocket_origin(origin_header: str, cors_origins: list[str]) -> bool:
    """Validate WebSocket Origin header against local desktop origins (blocks CSWSH & 'null')."""
    raw_stripped = origin_header.strip().lower()
    if not raw_stripped or raw_stripped == "null":
        return False
    if raw_stripped == "file://" or raw_stripped.startswith("file:///"):
        return True
    normalized = raw_stripped.rstrip("/")

    parsed = urlparse(normalized)
    if not parsed.scheme or not parsed.netloc:
        return False
    canonical = f"{parsed.scheme}://{parsed.netloc}"

    allowed_origins: set[str] = set()
    for candidate in cors_origins:
        c_norm = candidate.strip().rstrip("/").lower()
        if not c_norm:
            continue
        c_parsed = urlparse(c_norm)
        if c_parsed.scheme and c_parsed.netloc:
            allowed_origins.add(f"{c_parsed.scheme}://{c_parsed.netloc}")
        else:
            allowed_origins.add(c_norm)

    return canonical in allowed_origins


class _PayloadTooLargeError(Exception):
    """Internal signal raised when streamed HTTP request body exceeds limit."""


class LocalHostAndBodyLimitMiddleware:
    """Pure ASGI middleware enforcing Host allowlist (anti-DNS-rebinding) and body size caps."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        configured_api_host: str = "127.0.0.1",
        max_body_bytes: int = MAX_HTTP_REQUEST_BODY_BYTES,
    ) -> None:
        self.app = app
        self._configured_api_host = configured_api_host
        self._max_body_bytes = max(1024, int(max_body_bytes))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope_type = scope.get("type")
        if scope_type not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        headers: dict[bytes, bytes] = {}
        for key, value in scope.get("headers", []):
            headers[key.lower()] = value

        host_raw = headers.get(b"host", b"").decode("latin-1", errors="replace")
        if not is_allowed_local_host(host_raw, configured_api_host=self._configured_api_host):
            if scope_type == "websocket":
                await send({"type": "websocket.close", "code": 1008, "reason": "Untrusted Host header."})
                return
            resp = JSONResponse(
                status_code=400,
                content={
                    "error": {
                        "code": "INVALID_HOST",
                        "message": "Untrusted Host header rejected.",
                        "details": {},
                    }
                },
            )
            await resp(scope, receive, send)
            return

        if scope_type != "http":
            await self.app(scope, receive, send)
            return

        content_length_raw = headers.get(b"content-length")
        if content_length_raw is not None:
            try:
                content_length = int(content_length_raw.decode("ascii").strip())
            except ValueError:
                resp = JSONResponse(
                    status_code=400,
                    content={
                        "error": {
                            "code": "INVALID_CONTENT_LENGTH",
                            "message": "Malformed Content-Length header.",
                            "details": {},
                        }
                    },
                )
                await resp(scope, receive, send)
                return

            if content_length > self._max_body_bytes:
                resp = JSONResponse(
                    status_code=413,
                    content={
                        "error": {
                            "code": "REQUEST_TOO_LARGE",
                            "message": f"Request payload exceeds maximum size of {self._max_body_bytes} bytes.",
                            "details": {"max_bytes": self._max_body_bytes},
                        }
                    },
                )
                await resp(scope, receive, send)
                return

        total_received = 0
        response_started = False

        async def _bounded_receive() -> Message:
            nonlocal total_received
            message = await receive()
            if message.get("type") == "http.request":
                chunk = message.get("body", b"")
                total_received += len(chunk)
                if total_received > self._max_body_bytes:
                    raise _PayloadTooLargeError()
            return message

        async def _tracked_send(message: Message) -> None:
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, _bounded_receive, _tracked_send)
        except _PayloadTooLargeError:
            if not response_started:
                resp = JSONResponse(
                    status_code=413,
                    content={
                        "error": {
                            "code": "REQUEST_TOO_LARGE",
                            "message": f"Request payload exceeds maximum size of {self._max_body_bytes} bytes.",
                            "details": {"max_bytes": self._max_body_bytes},
                        }
                    },
                )
                await resp(scope, receive, send)
