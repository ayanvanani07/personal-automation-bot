"""Google Calendar ID and IANA timezone validation helpers."""

import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.constants import IntegrationErrorCode, IntegrationProvider
from app.integrations.exceptions import IntegrationError

_CAL_ID_RE = re.compile(r"^[A-Za-z0-9@._-]{1,256}$")


def validate_calendar_identifier(value: str, *, field_name: str = "calendar_id") -> str:
    stripped = (value or "").strip()
    if not _CAL_ID_RE.match(stripped) or ".." in stripped or "/" in stripped or "\\" in stripped:
        raise IntegrationError(
            IntegrationErrorCode.INVALID_REQUEST,
            f"Invalid Google Calendar '{field_name}' identifier.",
            provider=IntegrationProvider.GOOGLE_CALENDAR.value,
        )
    return stripped


def validate_calendar_timezone(tz_name: str) -> ZoneInfo:
    clean = (tz_name or "").strip()
    try:
        return ZoneInfo(clean)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise IntegrationError(
            IntegrationErrorCode.INVALID_REQUEST,
            f"Invalid IANA timezone identifier '{clean}'.",
            provider=IntegrationProvider.GOOGLE_CALENDAR.value,
        ) from exc
