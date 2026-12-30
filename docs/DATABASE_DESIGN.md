# Database Design

## 1. Overview & Architecture

Personal Automation Bot uses **SQLAlchemy 2.x** typed ORM (`Mapped`, `mapped_column`) backed by **SQLite** by default (`storage/database/personal_automation_bot.db`) and managed through **Alembic** schema migrations.

- **Portable Primary Keys**: All models inherit `UUIDPrimaryKeyMixin` (`sqlalchemy.Uuid(as_uuid=True)`), compatible with both SQLite and future PostgreSQL backends.
- **Timezone-Aware UTC Timestamps**: `UTCDateTime` (`app/database/base.py`) normalizes datetimes to UTC on write and restores `tzinfo=UTC` when reading back from SQLite.
- **SQLite Pragmas**: Every connection (`app/database/session.py`) configures:
  - `PRAGMA foreign_keys=ON`
  - `PRAGMA busy_timeout=5000`
  - `PRAGMA journal_mode=WAL` (for file-backed SQLite)
- **Session Lifecycle**: Request-scoped sessions are injected via `get_db_session()` (with automatic rollback on exceptions) and atomic service/background work uses `session_scope()`.

---

## 2. Entity Relationship Summary

```text
conversations ──< messages          (ondelete: CASCADE)
conversations ──< tasks             (ondelete: SET NULL — preserves task history)
conversations ──< ai_plans          (ondelete: CASCADE)
ai_plans      ──< ai_plan_steps     (ondelete: CASCADE, unique(plan_id, sequence), unique(plan_id, step_id))
ai_plans      ──  automation_executions (1:1 via unique plan_id, ondelete: RESTRICT)
tasks         ──  automation_executions (1:1 via unique task_id, ondelete: RESTRICT)
automation_executions ──< automation_execution_steps (ondelete: CASCADE, unique(execution_id, sequence), unique(execution_id, step_id))
tasks         ──< task_steps        (ondelete: RESTRICT, unique(task_id, sequence))
tasks         ──< approvals         (ondelete: RESTRICT)
task_steps    ──< approvals         (ondelete: RESTRICT, nullable)
tasks         ──< execution_logs    (ondelete: RESTRICT, nullable)
task_steps    ──< execution_logs    (ondelete: RESTRICT, nullable)
workflows     ──< schedules         (ondelete: RESTRICT, nullable in Phase 9)
ai_plans      ──< schedules         (ondelete: SET NULL, nullable)
schedules     ──< schedule_executions (ondelete: SET NULL — preserves execution audit history)
ai_plans      ──< schedule_executions (ondelete: SET NULL, per-occurrence cloned plan)
automation_executions ── schedule_executions (1:1 via unique execution_id, ondelete: SET NULL)
integration_connections ──< integration_sync_states (ondelete: CASCADE, unique(connection_id, resource_type))
memories                ──< memory_access_logs      (ondelete: CASCADE — irreversible non-content log cleanup)
workflows               ──< workflow_patterns       (ondelete: SET NULL)
automation_executions   ──< workflow_patterns       (ondelete: SET NULL, nullable last_execution_id)
workflow_patterns       ──< workflow_recommendations(ondelete: CASCADE, unique recommendation_key)
workflows               ──< workflow_recommendations(ondelete: SET NULL)
workflow_patterns       ──< workflow_feedback       (ondelete: CASCADE)
automation_executions   ──< workflow_feedback       (ondelete: CASCADE)
app_settings                        (standalone typed config store)
tools                               (standalone tool config store; Phase 7 extended category check constraint)
windows_application_definitions     (user-registered custom Windows executables & launch preferences)
ai_provider_configs                 (standalone non-secret AI provider state)
```

---

## 3. Core Models (`backend/app/models/`)

1. **`AppSetting` (`app_settings`)**: `id`, `key` (unique, indexed), `value`, `value_type` (`string|integer|float|boolean|json`), `description`, `created_at`, `updated_at`. Rejects secret/credential-named keys.
2. **`Conversation` (`conversations`)**: `id`, `title`, `status` (`active|archived`), `created_at`, `updated_at`.
3. **`Message` (`messages`)**: `id`, `conversation_id` (FK, indexed), `role` (`user|assistant|system|tool`), `content`, `metadata` (JSON, mapped to `metadata_json`), `created_at`. Composite index on `(conversation_id, created_at)`.
4. **`Task` (`tasks`)**: `id`, `conversation_id` (nullable FK), `title`, `description`, `status` (`pending|queued|running|awaiting_approval|completed|failed|cancelled`), `priority` (`1..10`), `error_message`, `created_at`, `updated_at`, `started_at`, `completed_at`. Composite index on `(status, created_at)`.
5. **`TaskStep` (`task_steps`)**: `id`, `task_id` (FK, indexed), `sequence` (`>= 1`, unique per task), `name`, `description`, `status`, `input_data` (JSON), `output_data` (JSON), `error_message`, `created_at`, `started_at`, `completed_at`.
6. **`Approval` (`approvals`)**: `id`, `task_id` (FK), `task_step_id` (nullable FK), `action_type`, `target`, `parameters_snapshot` (JSON), `status` (`pending|approved|rejected|expired|cancelled`), `requested_at`, `decided_at`, `consumed_at` (indexed single-use consumption timestamp), `expires_at` (indexed nullable Phase 9 approval TTL deadline), `rejection_reason`.
7. **`ExecutionLog` (`execution_logs`)**: `id`, `task_id` (nullable FK), `task_step_id` (nullable FK), `level` (`DEBUG|INFO|WARNING|ERROR|CRITICAL`), `event_type`, `message`, `metadata` (JSON, mapped to `metadata_json`), `created_at`. Composite index on `(task_id, created_at)`.
8. **`Tool` (`tools`)**: `id`, `name` (unique), `description`, `category` (`filesystem|desktop|browser|system|integration|windows_application|windows_window|windows_input|process`), `enabled`, `configuration` (JSON), `created_at`, `updated_at`.
9. **`Workflow` (`workflows`)**: `id`, `name` (unique), `description`, `definition` (JSON), `enabled`, `created_at`, `updated_at`.
10. **`Schedule` (`schedules`)**: `id`, `workflow_id` (nullable FK `workflows.id`), `plan_id` (nullable FK `ai_plans.id` `ondelete: SET NULL`), `name` (unique), `description`, `trigger_type` (`cron|interval|date`), `trigger_configuration` (JSON), `plan_snapshot` (JSON, sanitized step blueprint), `timezone` (IANA identifier), `dst_policy` (`EARLIER|LATER|SKIP|RAISE`), `status` (`ACTIVE|PAUSED|DISABLED|COMPLETED|FAILED|CANCELLED`), `enabled`, `misfire_policy` (`SKIP|RUN_ONCE_AFTER_RESTART|RUN_IF_WITHIN_GRACE_PERIOD`), `grace_period_seconds`, `approval_policy` (`WAIT_FOR_APPROVAL|SKIP_IF_APPROVAL_REQUIRED`), `max_retries`, `retry_backoff_seconds`, `max_frequency_seconds`, `created_by`, `next_run_at`, `last_run_at`, `disabled_at`, `last_error`, `created_at`, `updated_at`. Never stores credentials or API keys.
11. **`AIProviderConfig` (`ai_provider_configs`)**: `id`, `provider_id` (unique, indexed), `provider_name`, `provider_type` (`local|cloud`), `pricing_category` (`free_local|free_cloud_limited|paid|trial_only|unknown`), `requires_api_key`, `requires_payment_method`, `requires_billing_account`, `supports_streaming`, `supports_structured_output`, `is_enabled`, `is_available`, `connection_status`, `connection_message`, `selected_model`, `configuration` (JSON, non-secret endpoint/timeout overrides only — never plaintext API keys), `free_tier_verified_at`, `free_tier_notes`, `last_tested_at`, `created_at`, `updated_at`.
12. **`AIPlan` (`ai_plans`)**: `id`, `conversation_id` (FK `ondelete: CASCADE`, indexed), `intent`, `confidence`, `user_request`, `summary`, `user_explanation`, `status` (`proposed|clarification_required|validated|awaiting_approval|blocked|validation_failed|cancelled`), `estimated_complexity` (`LOW|MEDIUM|HIGH`), `requires_clarification`, `clarification_question`, `collected_parameters` (JSON, sanitized), `missing_parameters` (JSON), `validation_errors` (JSON), `provider_id`, `model_id`, `is_validated`, `cancelled_at`, `created_at`, `updated_at`. Composite index on `(conversation_id, created_at)`.
13. **`AIPlanStep` (`ai_plan_steps`)**: `id`, `plan_id` (FK `ondelete: CASCADE`, indexed), `step_id`, `sequence` (`>= 1`, unique per plan), `tool_name` (indexed), `description`, `parameters` (JSON, sanitized), `depends_on` (JSON), `risk_level` (`low|medium|high|critical` — server-calculated), `policy_decision` (`allow|require_approval|deny` — server-calculated), `requires_approval`, `policy_reason`, `validation_status` (`valid|blocked|invalid`), `created_at`.
14. **`AutomationExecution` (`automation_executions`)**: `id`, `plan_id` (unique FK `ai_plans.id`), `conversation_id` (nullable FK `conversations.id`), `task_id` (unique FK `tasks.id`), `status` (`CREATED|VALIDATING|AWAITING_APPROVAL|READY|RUNNING|PAUSED|CANCELLING|CANCELLED|COMPLETED|PARTIALLY_COMPLETED|FAILED|BLOCKED`), `current_step_id`, `total_steps`, `completed_steps`, `failed_steps`, `skipped_steps`, `dry_run`, `active_lock_token`, `request_id`, `latest_event`, `error_message`, `recovery_note`, `started_at`, `completed_at`, `cancelled_at`, `created_at`, `updated_at`.
15. **`AutomationExecutionStep` (`automation_execution_steps`)**: `id`, `execution_id` (FK `ondelete: CASCADE`), `plan_step_id` (FK `ai_plan_steps.id`), `task_step_id` (unique FK `task_steps.id`), `approval_id` (nullable FK `approvals.id`), `step_id`, `sequence`, `tool_name`, `description`, `raw_parameters` (JSON), `resolved_parameters` (JSON), `depends_on` (JSON), `status` (`PENDING|VALIDATING|AWAITING_APPROVAL|READY|RUNNING|SUCCEEDED|FAILED|SKIPPED|BLOCKED|CANCELLED`), `risk_level`, `policy_decision`, `requires_approval`, `is_destructive`, `approval_consumed`, `retry_count`, `result_summary`, `output_data` (JSON, bounded/redacted), `error_code`, `error_message`, `duration_ms`, `started_at`, `completed_at`, `created_at`, `updated_at`.
16. **`WindowsApplicationDefinition` (`windows_application_definitions`)**: `id`, `app_id` (unique, indexed), `display_name`, `executable_path`, `category`, `source_type` (`custom|catalog_override`), `aliases` (JSON), `description`, `launch_preferences` (JSON), `enabled`, `created_at`, `updated_at`. Never stores window titles or keystroke history.
17. **`BrowserSessionRecord` (`browser_sessions`)**: `id`, `browser_type` (`chromium`), `session_name`, `headless`, `status` (`creating|active|disconnected|closed|failed`), `active_page_id`, `page_count`, `current_url` (sanitized), `current_title`, `error_message`, `created_at`, `last_activity_at`, `closed_at`. Strictly excludes browser cookies, passwords, or auth session tokens.
18. **`ScheduleExecution` (`schedule_executions`)**: `id`, `schedule_id` (nullable FK `schedules.id` `ondelete: SET NULL`), `schedule_name` (retained snapshot name), `plan_id` (nullable FK `ai_plans.id`), `execution_id` (unique nullable FK `automation_executions.id` `ondelete: SET NULL`), `claim_key` (unique transactional claim lock), `scheduled_time`, `actual_start_time`, `completion_time`, `execution_status` (`CLAIMED|RUNNING|AWAITING_APPROVAL|COMPLETED|PARTIALLY_COMPLETED|FAILED|SKIPPED|BLOCKED|CANCELLED|RETRYING`), `retry_count`, `error_information`, `result_summary`, `is_misfire`, `recovery_reason`, `created_at`.
19. **`IntegrationConnection` (`integration_connections`)**: `id`, `provider` (`gmail|google_calendar|github`), `account_identifier` (normalized lowercase), `display_name`, `connection_status` (`disconnected|connecting|connected|expired|revoked|error`), `credential_ref` (vault key reference ONLY — zero plaintext tokens stored), `granted_scopes` (JSON list), `connected_at`, `last_synced_at`, `last_health_check_at`, `last_error`, `metadata_json` (JSON), `created_at`, `updated_at`. Unique `(provider, account_identifier)` enables multi-account connections.
20. **`IntegrationSyncState` (`integration_sync_states`)**: `id`, `connection_id` (FK `integration_connections.id` `ondelete: CASCADE`), `resource_type`, `sync_cursor`, `last_synced_at`, `sync_status` (`idle|syncing|completed|failed`), `error_information`, `created_at`, `updated_at`. Unique `(connection_id, resource_type)`.
21. **`Memory` (`memories`)**: `id`, `memory_type`, `category` (`user_preferences|personal_context|project_memory|workflow_memory|temporary_context|system_knowledge`), `title`, `content`, `normalized_content`, `content_hash`, `source_type`, `source_reference`, `confidence_score`, `importance_score`, `relevance_score`, `is_user_approved`, `is_important`, `is_archived`, `metadata_json`, `expires_at`, `last_accessed_at`, `created_at`, `updated_at`. Never persists credentials or plaintext secrets.
22. **`MemoryAccessLog` (`memory_access_logs`)**: `id`, `memory_id` (FK `memories.id` `ondelete: CASCADE`), `access_type`, `access_source`, `accessed_at`. Records zero memory content so deleted memories never leave content behind.
23. **`WorkflowPattern` (`workflow_patterns`)**: `id`, `workflow_id` (nullable FK `workflows.id` `ondelete: SET NULL`), `name`, `description`, `pattern_type`, `pattern_signature` (unique), `workflow_definition` (sanitized step blueprint), `execution_count`, `success_count`, `failure_count`, `avg_duration_ms`, `last_execution_id` (nullable FK `automation_executions.id` `ondelete: SET NULL`), `last_executed_at`, `created_at`, `updated_at`.
24. **`WorkflowRecommendation` (`workflow_recommendations`)**: `id`, `workflow_pattern_id` (nullable FK `workflow_patterns.id` `ondelete: CASCADE`), `workflow_id` (nullable FK `workflows.id` `ondelete: SET NULL`), `recommendation_type`, `recommendation_key` (unique deduplication key), `title`, `reason`, `estimated_benefit`, `suggested_definition`, `status` (`pending|accepted|dismissed`), `decided_at`, `created_at`, `updated_at`.
25. **`WorkflowFeedback` (`workflow_feedback`)**: `id`, `workflow_pattern_id` (nullable FK `workflow_patterns.id` `ondelete: CASCADE`), `workflow_id` (nullable FK `workflows.id` `ondelete: SET NULL`), `execution_id` (FK `automation_executions.id` `ondelete: CASCADE`), `user_rating` (`successful|partially_successful|failed|not_useful|needs_improvement`), `feedback_text`, `created_at`.

---

## 4. Alembic Migrations & Pre-Alembic Upgrade Safety

- Configuration: `backend/alembic.ini` points to `app/database/migrations` (`env.py` resolves `DATABASE_URL` from `Settings` or `-x db_url=...` and enables SQLite `render_as_batch=True`).
- Startup (`app/database/initialization.py`): Executes `alembic upgrade head` automatically when `AUTO_RUN_MIGRATIONS=true` rather than calling `Base.metadata.create_all()`.
- **Pre-Alembic Safety**: If an existing SQLite database predates `alembic_version` and already contains any schema tables, `_prepare_pre_alembic_database()` preserves existing user tables and rows, creates only missing tables if partial, stamps the initial migration revision (`6668fbe4fb3c`), and then upgrades cleanly to `head`.
- **Standard Commands** (from `backend/`):
  ```powershell
  alembic upgrade head
  alembic downgrade -1
  alembic revision --autogenerate -m "describe_change"
  ```
