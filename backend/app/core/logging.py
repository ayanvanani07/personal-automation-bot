"""Centralized logging with request correlation IDs and rotating file output."""

import logging
import re
from contextvars import ContextVar
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.utils.path_utils import ensure_directory

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(request_id)s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

_SENSITIVE_PATTERN = re.compile(
    r"(?i)(authorization|x-goog-api-key|api[_-]?key|token|secret|password)\s*[:=]\s*([^\s,;]+)"
)
_BEARER_PATTERN = re.compile(r"(?i)\b(Bearer)\s+([A-Za-z0-9._~+/=-]{8,})")
_TOKEN_PREFIX_PATTERN = re.compile(
    r"\b(?:AIza[0-9A-Za-z_-]{20,}|gsk_[A-Za-z0-9_-]{12,}|sk-[A-Za-z0-9_-]{12,}|"
    r"gh[pousr]_[A-Za-z0-9_]{12,}|ya29\.[0-9A-Za-z_.-]{10,})"
)


def redact_sensitive_text(message: str) -> str:
    """Mask credential-like key/value substrings and API key tokens before emitting logs."""
    redacted = _BEARER_PATTERN.sub(r"\1 [REDACTED]", message)
    redacted = _TOKEN_PREFIX_PATTERN.sub("[REDACTED_TOKEN]", redacted)
    return _SENSITIVE_PATTERN.sub(r"\1=[REDACTED]", redacted)


class RequestCorrelationFilter(logging.Filter):
    """Attach active request correlation ID to every emitted log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        if record.args:
            try:
                formatted = record.getMessage()
            except (TypeError, ValueError):
                formatted = str(record.msg)
            record.msg = redact_sensitive_text(formatted)
            record.args = None
        elif isinstance(record.msg, str):
            record.msg = redact_sensitive_text(record.msg)
        return True


def configure_logging(
    log_level: str = "INFO",
    log_file: Path | None = None,
    *,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 3,
) -> None:
    """Configure root application logging safely without duplicate handlers."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    formatter = logging.Formatter(fmt=LOG_FORMAT, datefmt=DATE_FORMAT)
    correlation_filter = RequestCorrelationFilter()

    for existing_handler in list(root_logger.handlers):
        root_logger.removeHandler(existing_handler)
        existing_handler.close()

    console_handler = logging.StreamHandler()
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(correlation_filter)
    root_logger.addHandler(console_handler)

    if log_file is not None:
        ensure_directory(log_file.parent)
        file_handler = RotatingFileHandler(
            filename=log_file,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        file_handler.addFilter(correlation_filter)
        root_logger.addHandler(file_handler)
