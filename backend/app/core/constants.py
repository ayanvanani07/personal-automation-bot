"""Application-wide constants and domain state enums."""

from enum import StrEnum

APP_NAME = "Personal Automation Bot"
APP_VERSION = "0.14.0-rc.1"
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
    "browser/screenshots",
    "browser/downloads",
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
    WINDOWS_APPLICATION = "windows_application"
    WINDOWS_WINDOW = "windows_window"
    WINDOWS_INPUT = "windows_input"
    PROCESS = "process"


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


class ProviderType(StrEnum):
    """Hosting location classification for AI providers."""

    LOCAL = "local"
    CLOUD = "cloud"


class ProviderPricingCategory(StrEnum):
    """Free-tier eligibility classification enforcing the zero-cost policy."""

    FREE_LOCAL = "free_local"
    FREE_CLOUD_LIMITED = "free_cloud_limited"
    PAID = "paid"
    TRIAL_ONLY = "trial_only"
    UNKNOWN = "unknown"


class ProviderConnectionStatus(StrEnum):
    """Observed connectivity state of an AI provider."""

    UNKNOWN = "unknown"
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    UNCONFIGURED = "unconfigured"
    QUOTA_EXHAUSTED = "quota_exhausted"
    ERROR = "error"
    BLOCKED = "blocked"


class AIErrorCode(StrEnum):
    """Normalized error codes surfaced across all AI provider adapters."""

    PROVIDER_NOT_FOUND = "PROVIDER_NOT_FOUND"
    PROVIDER_DISABLED = "PROVIDER_DISABLED"
    PROVIDER_NOT_CONFIGURED = "PROVIDER_NOT_CONFIGURED"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    CONNECTION_FAILED = "CONNECTION_FAILED"
    AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED"
    MODEL_NOT_FOUND = "MODEL_NOT_FOUND"
    MODEL_NOT_AVAILABLE = "MODEL_NOT_AVAILABLE"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"
    FREE_QUOTA_EXHAUSTED = "FREE_QUOTA_EXHAUSTED"
    REQUEST_TIMEOUT = "REQUEST_TIMEOUT"
    INVALID_RESPONSE = "INVALID_RESPONSE"
    UNSUPPORTED_CAPABILITY = "UNSUPPORTED_CAPABILITY"
    PAID_PROVIDER_BLOCKED = "PAID_PROVIDER_BLOCKED"


class OrchestrationIntent(StrEnum):
    """Normalized natural-language user intent categories."""

    GENERAL_QUESTION = "GENERAL_QUESTION"
    OPEN_APPLICATION = "OPEN_APPLICATION"
    FILE_OPERATION = "FILE_OPERATION"
    DIRECTORY_OPERATION = "DIRECTORY_OPERATION"
    SYSTEM_INFORMATION = "SYSTEM_INFORMATION"
    PROCESS_INFORMATION = "PROCESS_INFORMATION"
    BROWSER_TASK = "BROWSER_TASK"
    EMAIL_TASK = "EMAIL_TASK"
    CALENDAR_TASK = "CALENDAR_TASK"
    GITHUB_TASK = "GITHUB_TASK"
    REMINDER_TASK = "REMINDER_TASK"
    WORKFLOW_REQUEST = "WORKFLOW_REQUEST"
    MULTI_STEP_TASK = "MULTI_STEP_TASK"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    UNSUPPORTED_REQUEST = "UNSUPPORTED_REQUEST"


class AIPlanStatus(StrEnum):
    """Lifecycle states for structured AI plans (execution excluded from Phase 5)."""

    PROPOSED = "proposed"
    CLARIFICATION_REQUIRED = "clarification_required"
    VALIDATED = "validated"
    AWAITING_APPROVAL = "awaiting_approval"
    BLOCKED = "blocked"
    VALIDATION_FAILED = "validation_failed"
    CANCELLED = "cancelled"


class PlanComplexity(StrEnum):
    """Estimated execution complexity tier for a proposed plan."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class OrchestrationErrorCode(StrEnum):
    """Normalized error codes surfaced by AI orchestration endpoints."""

    INVALID_USER_REQUEST = "INVALID_USER_REQUEST"
    INTENT_CLASSIFICATION_FAILED = "INTENT_CLASSIFICATION_FAILED"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    CONTEXT_BUILD_FAILED = "CONTEXT_BUILD_FAILED"
    PLAN_GENERATION_FAILED = "PLAN_GENERATION_FAILED"
    PLAN_VALIDATION_FAILED = "PLAN_VALIDATION_FAILED"
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    TOOL_DISABLED = "TOOL_DISABLED"
    INVALID_TOOL_PARAMETERS = "INVALID_TOOL_PARAMETERS"
    INVALID_PLAN_DEPENDENCY = "INVALID_PLAN_DEPENDENCY"
    PLAN_TOO_LARGE = "PLAN_TOO_LARGE"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    PROVIDER_QUOTA_EXHAUSTED = "PROVIDER_QUOTA_EXHAUSTED"
    REQUEST_TIMEOUT = "REQUEST_TIMEOUT"
    UNSUPPORTED_INTENT = "UNSUPPORTED_INTENT"


class ExecutionStatus(StrEnum):
    """Lifecycle states for automation plan executions."""

    CREATED = "CREATED"
    VALIDATING = "VALIDATING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    READY = "READY"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    CANCELLING = "CANCELLING"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"
    PARTIALLY_COMPLETED = "PARTIALLY_COMPLETED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"


TERMINAL_EXECUTION_STATUSES: frozenset[ExecutionStatus] = frozenset(
    {
        ExecutionStatus.CANCELLED,
        ExecutionStatus.COMPLETED,
        ExecutionStatus.PARTIALLY_COMPLETED,
        ExecutionStatus.FAILED,
        ExecutionStatus.BLOCKED,
    }
)


ALLOWED_EXECUTION_TRANSITIONS: dict[ExecutionStatus, frozenset[ExecutionStatus]] = {
    ExecutionStatus.CREATED: frozenset(
        {
            ExecutionStatus.VALIDATING,
            ExecutionStatus.CANCELLING,
            ExecutionStatus.CANCELLED,
            ExecutionStatus.BLOCKED,
            ExecutionStatus.FAILED,
        }
    ),
    ExecutionStatus.VALIDATING: frozenset(
        {
            ExecutionStatus.READY,
            ExecutionStatus.AWAITING_APPROVAL,
            ExecutionStatus.BLOCKED,
            ExecutionStatus.FAILED,
            ExecutionStatus.CANCELLING,
            ExecutionStatus.CANCELLED,
        }
    ),
    ExecutionStatus.AWAITING_APPROVAL: frozenset(
        {
            ExecutionStatus.VALIDATING,
            ExecutionStatus.READY,
            ExecutionStatus.RUNNING,
            ExecutionStatus.BLOCKED,
            ExecutionStatus.CANCELLING,
            ExecutionStatus.CANCELLED,
            ExecutionStatus.FAILED,
        }
    ),
    ExecutionStatus.READY: frozenset(
        {
            ExecutionStatus.RUNNING,
            ExecutionStatus.AWAITING_APPROVAL,
            ExecutionStatus.BLOCKED,
            ExecutionStatus.CANCELLING,
            ExecutionStatus.CANCELLED,
            ExecutionStatus.FAILED,
        }
    ),
    ExecutionStatus.RUNNING: frozenset(
        {
            ExecutionStatus.AWAITING_APPROVAL,
            ExecutionStatus.PAUSED,
            ExecutionStatus.CANCELLING,
            ExecutionStatus.CANCELLED,
            ExecutionStatus.COMPLETED,
            ExecutionStatus.PARTIALLY_COMPLETED,
            ExecutionStatus.FAILED,
            ExecutionStatus.BLOCKED,
        }
    ),
    ExecutionStatus.PAUSED: frozenset(
        {
            ExecutionStatus.VALIDATING,
            ExecutionStatus.READY,
            ExecutionStatus.RUNNING,
            ExecutionStatus.CANCELLING,
            ExecutionStatus.CANCELLED,
            ExecutionStatus.FAILED,
        }
    ),
    ExecutionStatus.CANCELLING: frozenset(
        {
            ExecutionStatus.CANCELLED,
            ExecutionStatus.PARTIALLY_COMPLETED,
            ExecutionStatus.FAILED,
        }
    ),
    ExecutionStatus.CANCELLED: frozenset(),
    ExecutionStatus.COMPLETED: frozenset(),
    ExecutionStatus.PARTIALLY_COMPLETED: frozenset({ExecutionStatus.VALIDATING, ExecutionStatus.RUNNING}),
    ExecutionStatus.FAILED: frozenset({ExecutionStatus.VALIDATING, ExecutionStatus.RUNNING}),
    ExecutionStatus.BLOCKED: frozenset(),
}


class ExecutionStepStatus(StrEnum):
    """Lifecycle states for individual automation execution steps."""

    PENDING = "PENDING"
    VALIDATING = "VALIDATING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    READY = "READY"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    BLOCKED = "BLOCKED"
    CANCELLED = "CANCELLED"


ALLOWED_EXECUTION_STEP_TRANSITIONS: dict[
    ExecutionStepStatus, frozenset[ExecutionStepStatus]
] = {
    ExecutionStepStatus.PENDING: frozenset(
        {
            ExecutionStepStatus.VALIDATING,
            ExecutionStepStatus.AWAITING_APPROVAL,
            ExecutionStepStatus.READY,
            ExecutionStepStatus.SKIPPED,
            ExecutionStepStatus.BLOCKED,
            ExecutionStepStatus.CANCELLED,
            ExecutionStepStatus.FAILED,
        }
    ),
    ExecutionStepStatus.VALIDATING: frozenset(
        {
            ExecutionStepStatus.AWAITING_APPROVAL,
            ExecutionStepStatus.READY,
            ExecutionStepStatus.BLOCKED,
            ExecutionStepStatus.FAILED,
            ExecutionStepStatus.CANCELLED,
        }
    ),
    ExecutionStepStatus.AWAITING_APPROVAL: frozenset(
        {
            ExecutionStepStatus.VALIDATING,
            ExecutionStepStatus.READY,
            ExecutionStepStatus.RUNNING,
            ExecutionStepStatus.BLOCKED,
            ExecutionStepStatus.CANCELLED,
            ExecutionStepStatus.FAILED,
        }
    ),
    ExecutionStepStatus.READY: frozenset(
        {
            ExecutionStepStatus.RUNNING,
            ExecutionStepStatus.AWAITING_APPROVAL,
            ExecutionStepStatus.BLOCKED,
            ExecutionStepStatus.CANCELLED,
            ExecutionStepStatus.FAILED,
            ExecutionStepStatus.SKIPPED,
        }
    ),
    ExecutionStepStatus.RUNNING: frozenset(
        {
            ExecutionStepStatus.SUCCEEDED,
            ExecutionStepStatus.FAILED,
            ExecutionStepStatus.BLOCKED,
            ExecutionStepStatus.CANCELLED,
        }
    ),
    ExecutionStepStatus.SUCCEEDED: frozenset(),
    ExecutionStepStatus.FAILED: frozenset({ExecutionStepStatus.VALIDATING, ExecutionStepStatus.READY}),
    ExecutionStepStatus.SKIPPED: frozenset(),
    ExecutionStepStatus.BLOCKED: frozenset(),
    ExecutionStepStatus.CANCELLED: frozenset(),
}


class ExecutionErrorCode(StrEnum):
    """Normalized execution error codes."""

    EXECUTION_NOT_FOUND = "EXECUTION_NOT_FOUND"
    PLAN_NOT_FOUND = "PLAN_NOT_FOUND"
    PLAN_NOT_VALIDATED = "PLAN_NOT_VALIDATED"
    PLAN_ALREADY_RUNNING = "PLAN_ALREADY_RUNNING"
    EXECUTION_ALREADY_EXISTS = "EXECUTION_ALREADY_EXISTS"
    INVALID_EXECUTION_STATE = "INVALID_EXECUTION_STATE"
    TOOL_NOT_FOUND = "TOOL_NOT_FOUND"
    TOOL_DISABLED = "TOOL_DISABLED"
    AUTHORIZATION_FAILED = "AUTHORIZATION_FAILED"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    APPROVAL_INVALID = "APPROVAL_INVALID"
    APPROVAL_ALREADY_CONSUMED = "APPROVAL_ALREADY_CONSUMED"
    PARAMETER_VALIDATION_FAILED = "PARAMETER_VALIDATION_FAILED"
    DEPENDENCY_FAILED = "DEPENDENCY_FAILED"
    STEP_EXECUTION_FAILED = "STEP_EXECUTION_FAILED"
    EXECUTION_TIMEOUT = "EXECUTION_TIMEOUT"
    EXECUTION_CANCELLED = "EXECUTION_CANCELLED"
    EXECUTION_INTERRUPTED = "EXECUTION_INTERRUPTED"
    RETRY_NOT_ALLOWED = "RETRY_NOT_ALLOWED"
    POLICY_BLOCKED = "POLICY_BLOCKED"


class WindowsErrorCode(StrEnum):
    """Normalized Phase 7 error codes for Windows desktop and advanced filesystem tools."""

    UNSUPPORTED_PLATFORM = "UNSUPPORTED_PLATFORM"
    APPLICATION_NOT_FOUND = "APPLICATION_NOT_FOUND"
    APPLICATION_NOT_REGISTERED = "APPLICATION_NOT_REGISTERED"
    EXECUTABLE_NOT_FOUND = "EXECUTABLE_NOT_FOUND"
    APPLICATION_LAUNCH_FAILED = "APPLICATION_LAUNCH_FAILED"
    WINDOW_NOT_FOUND = "WINDOW_NOT_FOUND"
    WINDOW_IDENTITY_CHANGED = "WINDOW_IDENTITY_CHANGED"
    WINDOW_OPERATION_FAILED = "WINDOW_OPERATION_FAILED"
    DESKTOP_SESSION_UNAVAILABLE = "DESKTOP_SESSION_UNAVAILABLE"
    INPUT_VALIDATION_FAILED = "INPUT_VALIDATION_FAILED"
    INVALID_SCREEN_COORDINATES = "INVALID_SCREEN_COORDINATES"
    PROTECTED_PROCESS = "PROTECTED_PROCESS"
    PROCESS_NOT_FOUND = "PROCESS_NOT_FOUND"
    PROCESS_ACCESS_DENIED = "PROCESS_ACCESS_DENIED"
    FILESYSTEM_ACCESS_DENIED = "FILESYSTEM_ACCESS_DENIED"
    DIRECTORY_NOT_FOUND = "DIRECTORY_NOT_FOUND"
    FILE_OPERATION_CONFLICT = "FILE_OPERATION_CONFLICT"
    OPERATION_CANCELLED = "OPERATION_CANCELLED"


class BrowserErrorCode(StrEnum):
    """Normalized Phase 8 error codes for Playwright browser automation."""

    BROWSER_UNAVAILABLE = "BROWSER_UNAVAILABLE"
    PLAYWRIGHT_NOT_INSTALLED = "PLAYWRIGHT_NOT_INSTALLED"
    BROWSER_BINARY_NOT_FOUND = "BROWSER_BINARY_NOT_FOUND"
    SESSION_NOT_FOUND = "SESSION_NOT_FOUND"
    SESSION_LIMIT_REACHED = "SESSION_LIMIT_REACHED"
    SESSION_DISCONNECTED = "SESSION_DISCONNECTED"
    PAGE_NOT_FOUND = "PAGE_NOT_FOUND"
    NAVIGATION_BLOCKED = "NAVIGATION_BLOCKED"
    INVALID_URL = "INVALID_URL"
    PRIVATE_NETWORK_BLOCKED = "PRIVATE_NETWORK_BLOCKED"
    REDIRECT_BLOCKED = "REDIRECT_BLOCKED"
    NAVIGATION_TIMEOUT = "NAVIGATION_TIMEOUT"
    ELEMENT_NOT_FOUND = "ELEMENT_NOT_FOUND"
    ELEMENT_AMBIGUOUS = "ELEMENT_AMBIGUOUS"
    ELEMENT_NOT_VISIBLE = "ELEMENT_NOT_VISIBLE"
    ELEMENT_DISABLED = "ELEMENT_DISABLED"
    INTERACTION_FAILED = "INTERACTION_FAILED"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    DOWNLOAD_BLOCKED = "DOWNLOAD_BLOCKED"
    DOWNLOAD_TOO_LARGE = "DOWNLOAD_TOO_LARGE"
    UNSUPPORTED_FILE_TYPE = "UNSUPPORTED_FILE_TYPE"
    SCREENSHOT_FAILED = "SCREENSHOT_FAILED"
    BROWSER_OPERATION_CANCELLED = "BROWSER_OPERATION_CANCELLED"


class ScheduleStatus(StrEnum):
    """Lifecycle states for persisted schedules."""

    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    DISABLED = "DISABLED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


ALLOWED_SCHEDULE_TRANSITIONS: dict[ScheduleStatus, frozenset[ScheduleStatus]] = {
    ScheduleStatus.ACTIVE: frozenset(
        {
            ScheduleStatus.PAUSED,
            ScheduleStatus.DISABLED,
            ScheduleStatus.COMPLETED,
            ScheduleStatus.FAILED,
            ScheduleStatus.CANCELLED,
        }
    ),
    ScheduleStatus.PAUSED: frozenset(
        {
            ScheduleStatus.ACTIVE,
            ScheduleStatus.DISABLED,
            ScheduleStatus.CANCELLED,
        }
    ),
    ScheduleStatus.DISABLED: frozenset(
        {
            ScheduleStatus.ACTIVE,
            ScheduleStatus.CANCELLED,
        }
    ),
    ScheduleStatus.FAILED: frozenset(
        {
            ScheduleStatus.ACTIVE,
            ScheduleStatus.DISABLED,
            ScheduleStatus.CANCELLED,
        }
    ),
    ScheduleStatus.COMPLETED: frozenset({ScheduleStatus.CANCELLED}),
    ScheduleStatus.CANCELLED: frozenset(),
}


class ScheduleExecutionStatus(StrEnum):
    """Execution states tracked per scheduled occurrence."""

    CLAIMED = "CLAIMED"
    RUNNING = "RUNNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    COMPLETED = "COMPLETED"
    PARTIALLY_COMPLETED = "PARTIALLY_COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    BLOCKED = "BLOCKED"
    CANCELLED = "CANCELLED"
    RETRYING = "RETRYING"


class ScheduleMisfirePolicy(StrEnum):
    """Misfire handling behavior when a scheduled occurrence is missed."""

    SKIP = "SKIP"
    RUN_ONCE_AFTER_RESTART = "RUN_ONCE_AFTER_RESTART"
    RUN_IF_WITHIN_GRACE_PERIOD = "RUN_IF_WITHIN_GRACE_PERIOD"


class ScheduleApprovalPolicy(StrEnum):
    """Approval gate behavior when a scheduled workflow contains high-risk steps."""

    WAIT_FOR_APPROVAL = "WAIT_FOR_APPROVAL"
    SKIP_IF_APPROVAL_REQUIRED = "SKIP_IF_APPROVAL_REQUIRED"


class DSTResolutionPolicy(StrEnum):
    """Deterministic DST resolution for ambiguous or nonexistent local datetimes."""

    EARLIER = "EARLIER"
    LATER = "LATER"
    SKIP = "SKIP"
    RAISE = "RAISE"


class SchedulerErrorCode(StrEnum):
    """Normalized Phase 9 scheduler error codes."""

    SCHEDULE_NOT_FOUND = "SCHEDULE_NOT_FOUND"
    DUPLICATE_SCHEDULE_NAME = "DUPLICATE_SCHEDULE_NAME"
    INVALID_TRIGGER_CONFIGURATION = "INVALID_TRIGGER_CONFIGURATION"
    INVALID_CRON_EXPRESSION = "INVALID_CRON_EXPRESSION"
    INVALID_TIMEZONE = "INVALID_TIMEZONE"
    AMBIGUOUS_LOCAL_TIME = "AMBIGUOUS_LOCAL_TIME"
    NONEXISTENT_LOCAL_TIME = "NONEXISTENT_LOCAL_TIME"
    FREQUENCY_LIMIT_EXCEEDED = "FREQUENCY_LIMIT_EXCEEDED"
    INVALID_SCHEDULE_TRANSITION = "INVALID_SCHEDULE_TRANSITION"
    PLAN_NOT_ELIGIBLE = "PLAN_NOT_ELIGIBLE"
    EXECUTION_ALREADY_CLAIMED = "EXECUTION_ALREADY_CLAIMED"
    SCHEDULER_ALREADY_RUNNING = "SCHEDULER_ALREADY_RUNNING"
    SCHEDULER_UNAVAILABLE = "SCHEDULER_UNAVAILABLE"
    RETRY_EXHAUSTED = "RETRY_EXHAUSTED"
    APPROVAL_EXPIRED = "APPROVAL_EXPIRED"


class IntegrationProvider(StrEnum):
    """Supported external service integration providers."""

    GMAIL = "gmail"
    GOOGLE_CALENDAR = "google_calendar"
    GITHUB = "github"


class IntegrationConnectionStatus(StrEnum):
    """Lifecycle and health states for connected integration accounts."""

    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    EXPIRED = "expired"
    REVOKED = "revoked"
    ERROR = "error"


class IntegrationSyncStatus(StrEnum):
    """Sync state markers per integration resource stream."""

    IDLE = "idle"
    SYNCING = "syncing"
    COMPLETED = "completed"
    FAILED = "failed"


class IntegrationErrorCode(StrEnum):
    """Normalized error codes surfaced across external integrations and OAuth flows."""

    INTEGRATION_NOT_FOUND = "INTEGRATION_NOT_FOUND"
    PROVIDER_NOT_SUPPORTED = "PROVIDER_NOT_SUPPORTED"
    CONNECTION_NOT_FOUND = "CONNECTION_NOT_FOUND"
    ACCOUNT_OWNERSHIP_MISMATCH = "ACCOUNT_OWNERSHIP_MISMATCH"
    OAUTH_NOT_CONFIGURED = "OAUTH_NOT_CONFIGURED"
    INVALID_OAUTH_STATE = "INVALID_OAUTH_STATE"
    OAUTH_STATE_REPLAYED = "OAUTH_STATE_REPLAYED"
    OAUTH_ORIGIN_MISMATCH = "OAUTH_ORIGIN_MISMATCH"
    OAUTH_EXCHANGE_FAILED = "OAUTH_EXCHANGE_FAILED"
    TOKEN_EXPIRED = "TOKEN_EXPIRED"
    TOKEN_REVOKED = "TOKEN_REVOKED"
    INSUFFICIENT_SCOPES = "INSUFFICIENT_SCOPES"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"
    QUOTA_EXCEEDED = "QUOTA_EXCEEDED"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    NETWORK_TIMEOUT = "NETWORK_TIMEOUT"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    INVALID_REQUEST = "INVALID_REQUEST"
    DUPLICATE_OPERATION_PREVENTED = "DUPLICATE_OPERATION_PREVENTED"


class MemoryCategory(StrEnum):
    """Structured memory categories enforced across Phase 11 memory pipelines."""

    USER_PREFERENCES = "user_preferences"
    PERSONAL_CONTEXT = "personal_context"
    PROJECT_MEMORY = "project_memory"
    WORKFLOW_MEMORY = "workflow_memory"
    TEMPORARY_CONTEXT = "temporary_context"
    SYSTEM_KNOWLEDGE = "system_knowledge"


class MemoryType(StrEnum):
    """Origin and structural form of stored memory items."""

    EXPLICIT = "explicit"
    EXTRACTED = "extracted"
    PREFERENCE = "preference"
    PROJECT = "project"
    WORKFLOW = "workflow"
    TEMPORARY = "temporary"
    SYSTEM = "system"


class MemorySourceType(StrEnum):
    """Origin channel for created or extracted memory records."""

    USER_INPUT = "user_input"
    CONVERSATION = "conversation"
    EXECUTION = "execution"
    WORKFLOW = "workflow"
    SYSTEM = "system"
    INTEGRATION = "integration"


class MemoryAccessType(StrEnum):
    """Audit event classifications recorded in MemoryAccessLog."""

    READ = "read"
    RETRIEVE = "retrieve"
    CREATE = "create"
    UPDATE = "update"
    ARCHIVE = "archive"
    RESTORE = "restore"
    DELETE = "delete"
    EXPIRE = "expire"
    EXTRACT = "extract"


class MemoryErrorCode(StrEnum):
    """Normalized Phase 11 error codes surfaced by the Memory subsystem."""

    MEMORY_NOT_FOUND = "MEMORY_NOT_FOUND"
    MEMORY_DISABLED = "MEMORY_DISABLED"
    MEMORY_POLICY_DENIED = "MEMORY_POLICY_DENIED"
    SENSITIVE_CONTENT_BLOCKED = "SENSITIVE_CONTENT_BLOCKED"
    DUPLICATE_MEMORY = "DUPLICATE_MEMORY"
    INVALID_MEMORY_CATEGORY = "INVALID_MEMORY_CATEGORY"
    MEMORY_APPROVAL_REQUIRED = "MEMORY_APPROVAL_REQUIRED"
    MEMORY_EXPIRED = "MEMORY_EXPIRED"


class WorkflowPatternType(StrEnum):
    """Detected recurring automation workflow pattern types."""

    REPEATED_SEQUENCE = "repeated_sequence"
    SCHEDULED_CANDIDATE = "scheduled_candidate"
    INTEGRATION_ROUTINE = "integration_routine"
    WORKSPACE_ROUTINE = "workspace_routine"
    CUSTOM_TEMPLATE = "custom_template"


class WorkflowRecommendationType(StrEnum):
    """Grounded workflow suggestion classifications."""

    REUSABLE_WORKFLOW = "reusable_workflow"
    SCHEDULED_WORKFLOW = "scheduled_workflow"
    OPTIMIZATION = "optimization"


class WorkflowRecommendationStatus(StrEnum):
    """User-controlled decision states for workflow recommendations."""

    PENDING = "pending"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"


class WorkflowFeedbackRating(StrEnum):
    """Structured user feedback ratings collected after automation executions."""

    SUCCESSFUL = "successful"
    PARTIALLY_SUCCESSFUL = "partially_successful"
    FAILED = "failed"
    NOT_USEFUL = "not_useful"
    NEEDS_IMPROVEMENT = "needs_improvement"


class WorkflowIntelligenceErrorCode(StrEnum):
    """Normalized error codes surfaced by Workflow Intelligence & templates."""

    PATTERN_NOT_FOUND = "PATTERN_NOT_FOUND"
    RECOMMENDATION_NOT_FOUND = "RECOMMENDATION_NOT_FOUND"
    WORKFLOW_NOT_FOUND = "WORKFLOW_NOT_FOUND"
    INVALID_RECOMMENDATION_STATE = "INVALID_RECOMMENDATION_STATE"
    EXECUTION_NOT_ELIGIBLE = "EXECUTION_NOT_ELIGIBLE"
    WORKFLOW_POLICY_DENIED = "WORKFLOW_POLICY_DENIED"
    WORKFLOW_CONFLICT = "WORKFLOW_CONFLICT"

