"""Unit tests for configuration, logging redaction, and path/ID utilities."""

from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import redact_sensitive_text
from app.utils.id_generator import generate_uuid, parse_uuid
from app.utils.path_utils import (
    ensure_storage_structure,
    get_backend_root,
    get_repo_root,
)


@pytest.mark.unit
def test_project_root_resolution() -> None:
    backend_root = get_backend_root()
    repo_root = get_repo_root()

    assert backend_root.name == "backend"
    assert (backend_root / "app" / "main.py").is_file()
    assert repo_root == backend_root.parent


@pytest.mark.unit
def test_settings_default_sqlite_path_inside_storage(tmp_path: Path) -> None:
    settings = Settings(storage_dir=tmp_path / "custom_storage")
    expected_db = (tmp_path / "custom_storage" / "database" / "personal_automation_bot.db").resolve()

    assert settings.resolved_database_path == expected_db
    assert settings.resolved_database_url == f"sqlite:///{expected_db.as_posix()}"


@pytest.mark.unit
def test_settings_parses_comma_separated_cors_origins() -> None:
    settings = Settings(cors_origins="http://localhost:5173, http://127.0.0.1:5173")

    assert settings.cors_origins == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


@pytest.mark.unit
def test_settings_validation_rejects_invalid_port_and_log_level() -> None:
    with pytest.raises(ValidationError):
        Settings(api_port=70000)

    with pytest.raises(ValidationError):
        Settings(log_level="VERBOSE")


@pytest.mark.unit
def test_settings_normalizes_api_prefix() -> None:
    settings = Settings(api_prefix="api/v2/")
    assert settings.api_prefix == "/api/v2"


@pytest.mark.unit
def test_ensure_storage_structure_creates_expected_folders(tmp_path: Path) -> None:
    storage_root = tmp_path / "storage"
    created = ensure_storage_structure(storage_root)

    for key in (
        "database",
        "logs",
        "artifacts/screenshots",
        "artifacts/downloads",
        "artifacts/reports",
        "browser",
        "backups",
    ):
        assert created[key].is_dir()


@pytest.mark.unit
def test_redact_sensitive_text_masks_credentials() -> None:
    raw = "Auth header authorization=Bearer123 token: my-secret-token password=letmein"
    redacted = redact_sensitive_text(raw)

    assert "Bearer123" not in redacted
    assert "my-secret-token" not in redacted
    assert "letmein" not in redacted
    assert "[REDACTED]" in redacted


@pytest.mark.unit
def test_uuid_generation_and_parsing() -> None:
    generated = generate_uuid()
    assert isinstance(generated, UUID)
    assert parse_uuid(str(generated)) == generated
