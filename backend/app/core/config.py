"""Environment-driven application configuration."""

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.constants import (
    API_V1_PREFIX,
    APP_NAME,
    APP_VERSION,
    DEFAULT_DATABASE_FILENAME,
    DEFAULT_LOG_FILENAME,
)
from app.utils.path_utils import get_backend_root, get_repo_root, is_frozen

_VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=None if is_frozen() else str(get_backend_root() / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = APP_NAME
    app_env: str = "production" if is_frozen() else "development"
    app_version: str = APP_VERSION
    debug: bool = not is_frozen()

    api_host: str = "127.0.0.1"
    api_port: int = 8000
    api_prefix: str = API_V1_PREFIX
    log_level: str = "INFO"
    log_max_bytes: int = 5 * 1024 * 1024
    log_backup_count: int = 3

    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )

    storage_dir: Path | None = None
    database_url: str | None = None
    auto_run_migrations: bool = True
    allowed_filesystem_roots: list[Path] = Field(default_factory=list)
    require_approval_for_high_risk: bool = True

    ai_default_provider: str = "ollama"
    ai_ollama_base_url: str = "http://127.0.0.1:11434"
    ai_request_timeout_seconds: float = 60.0
    ai_allow_cloud_providers: bool = True
    execution_step_timeout_seconds: float = 30.0
    browser_default_headless: bool = True
    browser_allow_visible_mode: bool = False
    browser_max_sessions: int = 3
    browser_max_pages_per_session: int = 6
    browser_idle_timeout_seconds: float = 900.0
    browser_operation_timeout_seconds: float = 15.0
    browser_max_download_bytes: int = 25 * 1024 * 1024
    browser_allowed_local_hosts: list[str] = Field(default_factory=list)
    scheduler_enabled: bool = True
    scheduler_min_interval_seconds: int = 60
    scheduler_grace_period_seconds: int = 300
    scheduler_max_retry_limit: int = 5
    scheduler_approval_expiration_seconds: int = 3600

    # Phase 10 OAuth & External Integrations (loaded strictly from environment; never hardcoded)
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: str | None = None
    google_oauth_redirect_uri: str = "http://127.0.0.1:8000/api/v1/integrations/oauth/gmail/callback"
    google_calendar_oauth_redirect_uri: str = (
        "http://127.0.0.1:8000/api/v1/integrations/oauth/google_calendar/callback"
    )
    github_oauth_client_id: str | None = None
    github_oauth_client_secret: str | None = None
    github_oauth_redirect_uri: str = "http://127.0.0.1:8000/api/v1/integrations/oauth/github/callback"
    integration_allowed_redirect_origins: list[str] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:8000",
            "http://localhost:8000",
            "http://127.0.0.1:5173",
            "http://localhost:5173",
        ]
    )
    integration_request_timeout_seconds: float = 15.0
    integration_max_retries: int = 2

    # Phase 11 Memory & Workflow Intelligence defaults (overridable via typed AppSetting keys)
    memory_enabled: bool = True
    memory_auto_extract_enabled: bool = True
    memory_temporary_ttl_seconds: int = 86400
    memory_retention_days: int = 90
    memory_require_approval_for_persistent: bool = True
    memory_max_context_items: int = 6
    memory_max_context_chars: int = 2400
    workflow_intelligence_enabled: bool = True
    workflow_min_pattern_occurrences: int = 2

    @field_validator("allowed_filesystem_roots", mode="before")
    @classmethod
    def _parse_allowed_roots(cls, value: object) -> list[Path]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if not stripped.startswith("["):
                return [Path(item.strip()) for item in stripped.split(",") if item.strip()]
        if isinstance(value, list):
            return [Path(str(item).strip()) for item in value if str(item).strip()]
        return list(value)  # type: ignore[arg-type]

    @field_validator("browser_allowed_local_hosts", mode="before")
    @classmethod
    def _parse_browser_local_hosts(cls, value: object) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if not stripped.startswith("["):
                raw_items = [item.strip() for item in stripped.split(",") if item.strip()]
            else:
                raw_items = [stripped]
        elif isinstance(value, list):
            raw_items = [str(item).strip() for item in value if str(item).strip()]
        else:
            raw_items = [str(item).strip() for item in list(value) if str(item).strip()]  # type: ignore[arg-type]

        normalized: list[str] = []
        for item in raw_items:
            cleaned = item.strip().lower().strip("[]").rstrip(".")
            if cleaned and cleaned not in normalized:
                normalized.append(cleaned)
        return normalized

    @field_validator("app_env")
    @classmethod
    def _validate_app_env(cls, value: str) -> str:
        normalized = value.strip().lower()
        return normalized or "development"

    @field_validator("api_port")
    @classmethod
    def _validate_api_port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("api_port must be between 1 and 65535.")
        return value

    @field_validator("ai_default_provider")
    @classmethod
    def _validate_ai_default_provider(cls, value: str) -> str:
        normalized = value.strip().lower()
        return normalized or "ollama"

    @field_validator("ai_ollama_base_url")
    @classmethod
    def _validate_ai_ollama_base_url(cls, value: str) -> str:
        stripped = value.strip().rstrip("/")
        if not stripped.startswith(("http://", "https://")):
            raise ValueError("ai_ollama_base_url must begin with http:// or https://.")
        return stripped

    @field_validator("ai_request_timeout_seconds")
    @classmethod
    def _validate_ai_timeout(cls, value: float) -> float:
        if not 1.0 <= value <= 600.0:
            raise ValueError("ai_request_timeout_seconds must be between 1 and 600.")
        return float(value)

    @field_validator("api_prefix")
    @classmethod
    def _validate_api_prefix(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            return API_V1_PREFIX
        if not stripped.startswith("/"):
            stripped = f"/{stripped}"
        return stripped.rstrip("/") or API_V1_PREFIX

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in _VALID_LOG_LEVELS:
            raise ValueError(f"log_level must be one of {sorted(_VALID_LOG_LEVELS)}.")
        return normalized

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if not stripped.startswith("["):
                return [item.strip() for item in stripped.split(",") if item.strip()]
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        return list(value)  # type: ignore[arg-type]

    @field_validator("integration_allowed_redirect_origins", mode="before")
    @classmethod
    def _parse_integration_redirect_origins(cls, value: object) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if not stripped.startswith("["):
                return [item.strip().rstrip("/") for item in stripped.split(",") if item.strip()]
        if isinstance(value, list):
            return [str(item).strip().rstrip("/") for item in value if str(item).strip()]
        return list(value)  # type: ignore[arg-type]

    @model_validator(mode="after")
    def _enforce_production_defaults(self) -> "Settings":
        """Ensure production runtime disables debug mode unless explicitly overridden."""
        if self.app_env == "production" and "debug" not in self.model_fields_set:
            self.debug = False
        return self

    @property
    def resolved_storage_dir(self) -> Path:
        """Resolve the local storage root directory safely across dev and packaged builds."""
        if self.storage_dir is not None:
            return self.storage_dir.expanduser().resolve()
        if is_frozen():
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                return (Path(local_app_data) / "PersonalAutomationBot" / "storage").resolve()
        return (get_repo_root() / "storage").resolve()

    @property
    def resolved_database_path(self) -> Path:
        """Resolve the default SQLite database file path."""
        return self.resolved_storage_dir / "database" / DEFAULT_DATABASE_FILENAME

    @property
    def resolved_database_url(self) -> str:
        """Return the active SQLAlchemy database URL, defaulting to local SQLite."""
        if self.database_url and self.database_url.strip():
            return self.database_url.strip()
        return f"sqlite:///{self.resolved_database_path.as_posix()}"

    @property
    def resolved_log_file(self) -> Path:
        """Resolve the backend log file path inside storage/logs."""
        return self.resolved_storage_dir / "logs" / DEFAULT_LOG_FILENAME

    @property
    def resolved_credentials_vault_path(self) -> Path:
        """Resolve the DPAPI-encrypted credentials vault file inside storage."""
        return self.resolved_storage_dir / "credentials.vault"

    @property
    def resolved_allowed_filesystem_roots(self) -> tuple[Path, ...]:
        """Resolve allowed filesystem root directories for safe file tools."""
        if self.allowed_filesystem_roots:
            return tuple(root.expanduser().resolve() for root in self.allowed_filesystem_roots)
        return (self.resolved_storage_dir,)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
