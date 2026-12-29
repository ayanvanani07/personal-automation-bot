"""Application-wide constants."""

APP_NAME = "Personal Automation Bot"
APP_VERSION = "0.1.0"
API_V1_PREFIX = "/api/v1"

DEFAULT_DATABASE_FILENAME = "personal_automation_bot.db"
DEFAULT_LOG_FILENAME = "backend.log"

STORAGE_SUBDIRS: tuple[str, ...] = (
    "database",
    "logs",
    "artifacts/screenshots",
    "artifacts/downloads",
    "artifacts/reports",
    "browser",
    "backups",
)
