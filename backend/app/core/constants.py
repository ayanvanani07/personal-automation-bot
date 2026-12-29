"""Application-wide constants and domain state enums."""

from enum import StrEnum

APP_NAME = "Personal Automation Bot"
APP_VERSION = "0.3.0"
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

SENSITIVE_KEY_MARKERS: tuple[str, ...] = (
    "secret",
    "password",
    "passwd",
    "token",
    "api_key",
    "apikey",
    "private_key",
    "credential",
    "auth_key",
)


class SettingValueType(StrEnum):
    """Supported typed values for persisted application settings."""

    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    JSON = "json"


class ConversationStatus(StrEnum):
    """Lifecycle states for a user conversation."""

    ACTIVE = "active"
    ARCHIVED = "archived"


class MessageRole(StrEnum):
    """Supported message author roles inside a conversation."""

    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"
    TOOL = "tool"


class TaskStatus(StrEnum):
    """Lifecycle states for persistent automation tasks."""

    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


ALLOWED_TASK_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.PENDING: frozenset(
        {
            TaskStatus.QUEUED,
            TaskStatus.RUNNING,
            TaskStatus.AWAITING_APPROVAL,
            TaskStatus.CANCELLED,
            TaskStatus.FAILED,
        }
    ),
    TaskStatus.QUEUED: frozenset(
        {
            TaskStatus.RUNNING,
            TaskStatus.AWAITING_APPROVAL,
            TaskStatus.CANCELLED,
            TaskStatus.FAILED,
        }
    ),
    TaskStatus.RUNNING: frozenset(
        {
            TaskStatus.AWAITING_APPROVAL,
            TaskStatus.COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
        }
    ),
    TaskStatus.AWAITING_APPROVAL: frozenset(
        {
            TaskStatus.RUNNING,
            TaskStatus.CANCELLED,
            TaskStatus.FAILED,
        }
    ),
    TaskStatus.COMPLETED: frozenset(),
    TaskStatus.FAILED: frozenset(),
    TaskStatus.CANCELLED: frozenset(),
}


class TaskStepStatus(StrEnum):
    """Lifecycle states for individual task steps."""

    PENDING = "pending"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class ApprovalStatus(StrEnum):
    """Lifecycle states for operation approval requests."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class LogLevel(StrEnum):
    """Supported persisted execution log levels."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class ToolCategory(StrEnum):
    """Tool categories recognized by persistence models."""

    FILESYSTEM = "filesystem"
    DESKTOP = "desktop"
    BROWSER = "browser"
    SYSTEM = "system"
    INTEGRATION = "integration"


class TriggerType(StrEnum):
    """Schedule trigger types recognized by persistence models."""

    CRON = "cron"
    INTERVAL = "interval"
    DATE = "date"


class RiskLevel(StrEnum):
    """Risk classification tiers for operations and automation tools."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class PolicyDecision(StrEnum):
    """Security policy evaluation outcomes."""

    ALLOW = "allow"
    REQUIRE_APPROVAL = "require_approval"
    DENY = "deny"

