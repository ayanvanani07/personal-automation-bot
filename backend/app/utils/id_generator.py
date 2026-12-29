"""UUID generation and parsing helpers."""

import uuid


def generate_uuid() -> uuid.UUID:
    """Return a random UUID4 identifier."""
    return uuid.uuid4()


def parse_uuid(value: str | uuid.UUID) -> uuid.UUID:
    """Parse and validate a UUID string or return an existing UUID instance."""
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))
