"""Gmail-specific validation helpers and schema exports."""

import re

from app.core.constants import IntegrationErrorCode, IntegrationProvider
from app.integrations.exceptions import IntegrationError

_GMAIL_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_CRLF_RE = re.compile(r"[\r\n]+")


def validate_gmail_identifier(value: str, *, field_name: str = "message_id") -> str:
    stripped = (value or "").strip()
    if not _GMAIL_ID_RE.match(stripped):
        raise IntegrationError(
            IntegrationErrorCode.INVALID_REQUEST,
            f"Invalid Gmail '{field_name}' format.",
            provider=IntegrationProvider.GMAIL.value,
        )
    return stripped


def sanitize_email_header_value(value: str, *, field_name: str) -> str:
    """Prevent CRLF header injection across To, Cc, Bcc, Subject, and In-Reply-To headers."""
    cleaned = _CRLF_RE.sub(" ", (value or "").strip())
    if not cleaned:
        raise IntegrationError(
            IntegrationErrorCode.INVALID_REQUEST,
            f"Email header '{field_name}' cannot be blank.",
            provider=IntegrationProvider.GMAIL.value,
        )
    return cleaned
