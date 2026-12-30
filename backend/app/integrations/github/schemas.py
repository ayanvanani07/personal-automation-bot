"""GitHub owner/repository identifier validation helpers."""

import re

from app.core.constants import IntegrationErrorCode, IntegrationProvider
from app.integrations.exceptions import IntegrationError

_REPO_RE = re.compile(r"^([A-Za-z0-9_.-]{1,100})/([A-Za-z0-9_.-]{1,100})$")


def parse_repository_slug(repository: str) -> tuple[str, str]:
    """Validate strict 'owner/repo' identifier preventing URL path injection."""
    cleaned = (repository or "").strip().strip("/")
    match = _REPO_RE.match(cleaned)
    if not match or ".." in cleaned:
        raise IntegrationError(
            IntegrationErrorCode.INVALID_REQUEST,
            f"Invalid GitHub repository identifier '{repository}'. Expected 'owner/repo'.",
            provider=IntegrationProvider.GITHUB.value,
        )
    return match.group(1), match.group(2)
