"""Production entrypoint for launching the packaged Personal Automation Bot backend."""

from __future__ import annotations

import argparse
import io
import logging
import multiprocessing
import os
import sys

import uvicorn
from app.core.config import get_settings
from app.main import create_app


def _ensure_safe_stdio() -> None:
    """Prevent uvicorn logging crashes when launched without an attached console handle."""
    if sys.stdout is None:
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        sys.stderr = io.StringIO()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse runtime server arguments for host, port, and log verbosity."""
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Personal Automation Bot Backend Server")
    parser.add_argument("--host", default=settings.api_host, help="Bind host (default 127.0.0.1)")
    parser.add_argument(
        "--port",
        type=int,
        default=settings.api_port,
        help="Bind TCP port (default 8000)",
    )
    parser.add_argument(
        "--log-level",
        default=settings.log_level.lower(),
        help="Uvicorn log level (default info)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Start Uvicorn with the production FastAPI application instance."""
    multiprocessing.freeze_support()
    _ensure_safe_stdio()

    args = parse_args(argv)
    # Keep runtime env synchronized when launched dynamically on an alternate port.
    os.environ["API_HOST"] = str(args.host)
    os.environ["API_PORT"] = str(args.port)
    get_settings.cache_clear()
    resolved_settings = get_settings()
    application = create_app(settings=resolved_settings)

    try:
        uvicorn.run(
            application,
            host=args.host,
            port=args.port,
            log_level=str(args.log_level).lower(),
            access_log=resolved_settings.debug,
            workers=1,
            reload=False,
        )
    except OSError as exc:
        logging.getLogger(__name__).critical(
            "Backend failed to bind %s:%s (%s).",
            args.host,
            args.port,
            exc,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
