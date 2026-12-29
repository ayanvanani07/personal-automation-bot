"""Environment-driven application configuration."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.constants import (
    API_V1_PREFIX,
    APP_NAME,
    APP_VERSION,
    DEFAULT_DATABASE_FILENAME,
    DEFAULT_LOG_FILENAME,
)
from app.utils.path_utils import get_backend_root, get_repo_root


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=str(get_backend_root() / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = APP_NAME
    app_env: str = "development"
    app_version: str = APP_VERSION
    debug: bool = True

    api_host: str = "127.0.0.1"
    api_port: int = 8000
    api_prefix: str = API_V1_PREFIX
    log_level: str = "INFO"

    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )

    storage_dir: Path | None = None
    database_url: str | None = None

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

    @property
    def resolved_storage_dir(self) -> Path:
        """Resolve the local storage root directory."""
        if self.storage_dir is not None:
            return self.storage_dir.expanduser().resolve()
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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
