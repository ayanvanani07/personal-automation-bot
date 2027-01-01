# API Documentation

Base URL (local development): `http://127.0.0.1:8000`  
API Prefix: `/api/v1`

Every HTTP response includes an `X-Request-ID` correlation header (propagated from the incoming `X-Request-ID` header if provided, or generated per request).

---

## Standard Error Format (`ErrorResponse`)

```json
{
  "error": "not_found",
  "message": "Task '00000000-0000-0000-0000-000000000000' was not found.",
  "details": {
    "resource": "Task",
    "identifier": "00000000-0000-0000-0000-000000000000"
  },
  "timestamp": "2026-12-30T02:15:00Z"
}
```

- `404 Not Found`: Missing resource (`error: "not_found"`)
- `409 Conflict`: Uniqueness/constraint conflict (`error: "conflict"` / `"database_conflict"`)
- `422 Unprocessable Content`: Validation or invalid state transition (`error: "validation_error"` / `"invalid_state_transition"`)
- `500 Internal Server Error`: Sanitized server/database failure without stack traces
- `503 Service Unavailable`: Health degraded when SQLite connectivity fails

---

## 1. Health & System Endpoints

### `GET /api/v1/health`

Returns `200 OK` when SQLite is reachable (`503` if disconnected):

```json
{
  "status": "ok",
  "service": "Personal Automation Bot",
  "version": "0.7.0",
  "environment": "development",
  "database": "connected",
  "timestamp": "2026-12-30T02:15:00Z"
}
```

### `GET /api/v1/system/status`

Returns non-sensitive runtime diagnostics (`service`, `version`, `environment`, `api_prefix`, `python_version`, `platform`, `database_dialect`, `database_connected`, `uptime_seconds`, `timestamp`).

---

## 2. Settings Endpoints

### `GET /api/v1/settings?limit=20&offset=0`

Returns paginated non-secret settings (`items`, `total`, `limit`, `offset`).

### `GET /api/v1/settings/{key}`

Returns a single setting or `404 Not Found`.

### `PUT /api/v1/settings/{key}`

Creates or updates a typed setting. Rejects credential-like keys (`*api_key*`, `*token*`, `*secret*`, `*password*`) and invalid typed values with `422`.

Request:
```json
{
  "value": "compact",
  "value_type": "string",
  "description": "UI layout density"
}
```

Response (`200 OK`):
```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "key": "ui.density",
  "value": "compact",
  "value_type": "string",
  "description": "UI layout density",
  "created_at": "2026-12-30T02:15:00Z",
  "updated_at": "2026-12-30T02:15:00Z"
}
```

### `GET /api/v1/settings/credentials`

Lists encrypted credential keys with masked previews (`[{"key": "github.pat", "masked_preview": "••••••••"}]`). Plaintext secrets are never returned.

### `PUT /api/v1/settings/credentials/{key}`

Encrypts and stores a write-only credential via Windows DPAPI (`{"value": "..."}`).

### `DELETE /api/v1/settings/credentials/{key}` (`204 No Content`)

Deletes a stored credential or returns `404`.

---

## 3. Conversation Endpoints

### `POST /api/v1/conversations` (`201 Created`)

Request:
```json
{
  "title": "Morning Ops Review"
}
```

### `GET /api/v1/conversations?status=active&limit=20&offset=0`

Lists conversations ordered by `updated_at DESC`, with optional `status` filter (`active` | `archived`).

### `GET /api/v1/conversations/{conversation_id}`

Returns conversation metadata or `404`.

### `PATCH /api/v1/conversations/{conversation_id}`

Updates `title` and/or `status`.

### `GET /api/v1/conversations/{conversation_id}/messages?limit=20&offset=0`

Returns paginated messages for the conversation in chronological order (`created_at ASC`).

---

## 4. Task Endpoints

### `POST /api/v1/tasks` (`201 Created`)

Creates a persistent task with optional ordered steps (execution deferred to Phase 4).

Request:
```json
{
  "title": "Inspect System Logs",
  "description": "Collect diagnostic details",
  "conversation_id": null,
  "priority": 3,
  "steps": [
    { "sequence": 1, "name": "Locate log directory" },
    { "sequence": 2, "name": "Read latest entries" }
  ]
}
```

### `GET /api/v1/tasks?status=pending&limit=20&offset=0`

Returns paginated task summaries with optional `status` and `conversation_id` filters.

### `GET /api/v1/tasks/{task_id}`

Returns task metadata along with its ordered `steps`, or `404` if missing.

---

## 5. Approval Endpoints

- `GET /api/v1/approvals?status=pending&limit=20&offset=0`: Lists approval requests.
- `POST /api/v1/approvals` (`201 Created`): Creates a pending approval snapshot (`task_id`, `action_type`, `target`, `parameters_snapshot`).
- `GET /api/v1/approvals/{approval_id}`: Retrieves an approval record (`404` if missing).
- `POST /api/v1/approvals/{approval_id}/approve`: Approves a pending request and emits `approval.decided`.
- `POST /api/v1/approvals/{approval_id}/reject`: Rejects a pending request with optional `{"reason": "..."}` and emits `approval.decided`.

---

## 6. Tool Registry & Execution Endpoints

- `GET /api/v1/tools?limit=20&offset=0`: Lists all registered tools merged with database `enabled` flags and `default_risk` metadata.
- `GET /api/v1/tools/{tool_name}`: Retrieves tool metadata and JSON parameter schema.
- `PATCH /api/v1/tools/{tool_name}`: Enables/disables a tool or updates its stored configuration (`{"enabled": false}`).
- `POST /api/v1/tools/{tool_name}/execute`: Evaluates `PermissionManager` (`RiskClassifier` + `PolicyEngine` + `ApprovalManager`). Returns:
  - `{"status": "executed", "result": {...}}` when permitted (or supplied with matching `approval_id`).
  - `{"status": "awaiting_approval", "approval_id": "..."}` when high/critical risk requires user approval.
  - `403 Forbidden` when denied by policy or tool disablement.

---

## 7. Audit Log & WebSocket Endpoints

- `GET /api/v1/logs?level=INFO&limit=30&offset=0`: Lists sanitized `ExecutionLog` entries newest-first.
- `WS /ws`: Emits `connected`, `pong` (on `"ping"`), `approval.requested`, `approval.decided`, `tool.executed`, `tool.updated`, `setting.updated`, `ai.provider_status_changed`, `ai.model_availability_changed`, `ai.provider_connection_failed`, `ai.provider_quota_exhausted`, `ai.intent_detected`, `ai.plan_generated`, `ai.plan_validation_completed`, `ai.clarification_required`, `ai.orchestration_failed`, `ai.provider_request_started`, `ai.provider_request_completed`, and `execution.*` (`execution.created`, `execution.validation_started`, `execution.validation_completed`, `execution.awaiting_approval`, `execution.started`, `execution.step_started`, `execution.step_completed`, `execution.step_failed`, `execution.step_skipped`, `execution.progress_updated`, `execution.cancellation_requested`, `execution.cancelled`, `execution.completed`, `execution.partially_completed`, `execution.failed`, `execution.blocked`) JSON events.

---

## 8. AI Providers & Free-Tier Configuration (`/api/v1/ai`)

All AI endpoints enforce the zero-cost default eligibility policy across all four registered providers (**Ollama**, **Google Gemini**, **Groq**, **OpenRouter**): `FREE_LOCAL` / verified `FREE_CLOUD_LIMITED` only by default, blocking paid models (or unverified OpenRouter pricing metadata) with `403 PAID_PROVIDER_BLOCKED` and maintaining zero automatic paid fallback (`allow_paid_fallback=false`). OpenRouter supports explicitly disabling `free_models_only` solely via explicit `confirm_allow_paid_models=true` consent.

- `GET /api/v1/ai/providers`: Lists registered AI providers (`ollama`, `gemini`, `groq`, `openrouter`) with capability, free-tier notes, encrypted credential presence (`has_api_key`), `last_connected_at`, `last_error`, per-provider `connect_timeout_seconds`, `timeout_seconds`, `temperature`, `max_tokens`, `stream_by_default`, `free_models_only`, `rate_limit_state`, `rate_limit_kind`, `retry_after_seconds`, `cooldown_until`, non-sensitive `rate_limit_details`, and verified probe status.
- `GET /api/v1/ai/providers/{provider_id}`: Returns detailed status and configuration for a provider (`404 PROVIDER_NOT_FOUND` if unknown).
- `PATCH /api/v1/ai/providers/{provider_id}`: Updates enablement, non-secret endpoint/runtime config (`base_url` loopback-validated for Ollama and HTTPS-validated for remote Gemini, Groq, and OpenRouter endpoints, `connect_timeout_seconds`, `timeout_seconds`, `temperature`, `max_tokens`, `stream_by_default`, OpenRouter `free_models_only` with `confirm_allow_paid_models=true`), `selected_model`, or write-only DPAPI-encrypted cloud API key (`api_key` / `clear_api_key`).
- `GET /api/v1/ai/providers/{provider_id}/status`: Retrieves persisted connection, `ollama_installed`, `selected_model_available`, `free_models_only`, and quota status metadata.
- `POST /api/v1/ai/providers/{provider_id}/connect` & `POST /api/v1/ai/providers/{provider_id}/test-connection`: Performs a live reachability/installation/auth probe (checking Windows Ollama binary availability and local daemon reachability for `ollama`, paginated `GET /v1beta/models` for `gemini`, `/openai/v1/models` for `groq`, or `/api/v1/models` pricing verification & catalog caching for `openrouter`), updates `last_connected_at` or `last_error`, selects a default free model when unset, and never fakes `connected` before a real check passes. In-flight probes and model refreshes capture a monotonic `state_revision` so concurrent `disconnect` or vault credential removal never gets overwritten by a finishing probe (`superseded: true`).
- `POST /api/v1/ai/providers/{provider_id}/disconnect`: Cleanly disconnects the provider, deletes any DPAPI-stored API key (`ai.gemini.api_key`, `ai.groq.api_key`, `ai.openrouter.api_key`), clears explicit cloud fallback if targeting that provider, sets `user_disconnected=true` so inference and chat remain blocked (`403 PROVIDER_DISABLED`) until explicitly reconnected, and emits an audit record.
- **Unified Provider Lifecycle & Error Parity (`Phase 15.3`)**: Updating or deleting an `ai.<provider>.api_key` vault credential via `PUT /api/v1/settings/credentials/{key}` or `DELETE /api/v1/settings/credentials/{key}` synchronizes the matching provider row immediately (`unconfigured`/`unknown`, bumping `state_revision`). All three cloud providers (`gemini`, `groq`, `openrouter`) normalize `408`/`413`/`429`/`5xx`, `Retry-After`, cooldown windows, and bounded retries consistently, while SSE/NDJSON test streams guarantee exactly one `done: true` completion event. See [UNIFIED_AI_PROVIDER_AUDIT_REPORT.md](UNIFIED_AI_PROVIDER_AUDIT_REPORT.md).
- `GET /api/v1/ai/models` & `GET /api/v1/ai/providers/{provider_id}/models` (`?include_all=true|false`): Discovers installed local Ollama models (with `psutil` hardware recommendations and `selected_model_available` flag), verified Free Tier Gemini models, Groq chat models, or OpenRouter models (`pricing_status`, `pricing_summary`, modalities, tool-calling, context window, and `is_selectable` status).
- `POST /api/v1/ai/providers/{provider_id}/models/pull`: Synchronously pulls a local Ollama model only when `{"model": "...", "confirm_download": true}` is explicitly submitted (`422` otherwise; `403` on `:cloud` tags).
- `POST /api/v1/ai/providers/{provider_id}/models/pull/start`, `GET /api/v1/ai/providers/ollama/models/pull/jobs`, `GET /api/v1/ai/providers/ollama/models/pull/{pull_id}`, & `POST /api/v1/ai/providers/ollama/models/pull/{pull_id}/cancel`: Launches a tracked background Ollama pull job emitting `ai.model_pull_progress` events, queries job progress (`total_bytes`, `completed_bytes`, `percent_complete`), refreshes installed models on completion, and supports safe cancellation.
- `DELETE /api/v1/ai/providers/{provider_id}/models` & `POST /api/v1/ai/providers/{provider_id}/models/delete`: Deletes an installed local Ollama model only after explicit `confirm_delete=true` confirmation, clearing `selected_model` if the active model was removed.
- `GET /api/v1/ai/configuration` & `PUT /api/v1/ai/configuration`: Reads and updates active `selected_provider_id`, `selected_model_id`, inference defaults (`timeout_seconds`, `temperature`, `stream_by_default`, `allow_cloud_providers`), and opt-in approved cloud fallback (`cloud_fallback_enabled=false` default, `cloud_fallback_provider_id`, `allow_paid_fallback=false`).
- `POST /api/v1/ai/generate`: Executes unified text or structured JSON (`response_format: "json"`) test generation on the active/requested free provider.
- `POST /api/v1/ai/generate/stream`: Streams normalized chunks via Server-Sent Events (`text/event-stream`).

Normalized error codes (`ErrorResponse.error`): `PROVIDER_NOT_FOUND`, `PROVIDER_DISABLED`, `PROVIDER_NOT_CONFIGURED`, `PROVIDER_UNAVAILABLE`, `CONNECTION_FAILED`, `AUTHENTICATION_FAILED`, `MODEL_NOT_FOUND`, `MODEL_NOT_AVAILABLE`, `RATE_LIMIT_EXCEEDED`, `FREE_QUOTA_EXHAUSTED`, `REQUEST_TIMEOUT`, `INVALID_RESPONSE`, `UNSUPPORTED_CAPABILITY`, and `PAID_PROVIDER_BLOCKED`.

---

## 9. AI Orchestration, Intent Understanding & Structured Planning (`/api/v1/ai`)

All orchestration endpoints run over the active zero-cost provider without directly executing tools (`Execution` remains outside Phase 5):

- `POST /api/v1/ai/understand`: Classifies natural-language instructions (`OrchestrationIntent`), extracts entities, detects clarification needs, and reports relevant enabled tools.
- `POST /api/v1/ai/plan`: Generates, deterministically validates (schemas, DAG dependencies, `RiskClassifier`, `PolicyEngine`), and persists an `AIPlan` (`422`/`403` on invalid schemas/dependencies/unknown or disabled tools/unsupported intents).
- `POST /api/v1/ai/chat`: Persists user message in `Conversation`, classifies intent, handles dialogue/clarification or plan generation, and saves assistant reply.
- `POST /api/v1/ai/conversations/{conversation_id}/continue`: Continues an existing conversation while preserving collected parameters and answering clarifications.
- `GET /api/v1/ai/plans`: Paginated listing of persisted `AIPlan` records filtered optionally by `conversation_id` or `status`.
- `GET /api/v1/ai/plans/{plan_id}`: Retrieves a structured `AIPlan` and its ordered validated steps.
- `POST /api/v1/ai/plans/{plan_id}/validate`: Deterministically re-validates a persisted plan against live `ToolRegistry` enablement and policies without calling the LLM again.
- `POST /api/v1/ai/plans/{plan_id}/cancel`: Marks a plan `cancelled` safely.

Normalized orchestration error codes (`ErrorResponse.error`): `INVALID_USER_REQUEST`, `INTENT_CLASSIFICATION_FAILED`, `CLARIFICATION_REQUIRED`, `CONTEXT_BUILD_FAILED`, `PLAN_GENERATION_FAILED`, `PLAN_VALIDATION_FAILED`, `UNKNOWN_TOOL`, `TOOL_DISABLED`, `INVALID_TOOL_PARAMETERS`, `INVALID_PLAN_DEPENDENCY`, `PLAN_TOO_LARGE`, `PROVIDER_UNAVAILABLE`, `PROVIDER_QUOTA_EXHAUSTED`, `REQUEST_TIMEOUT`, and `UNSUPPORTED_INTENT`.

---

## 10. Plan-Driven Automation Executions (`/api/v1/executions`)

All execution endpoints require a validated persisted `AIPlan` (`plan_id`) and prohibit raw `{tool_name, parameters}` bypass payloads (`extra="forbid"`):

- `POST /api/v1/executions` (`201 Created`): Creates an `AutomationExecution` tied 1:1 to a validated `AIPlan` (rejecting duplicate runs with `409 EXECUTION_ALREADY_EXISTS`) and optionally starts eligible steps (`auto_start=true`).
- `GET /api/v1/executions`: Lists persisted executions with optional `status`, `conversation_id`, and `plan_id` filters and pagination.
- `GET /api/v1/executions/{execution_id}`: Returns execution summary metadata and ordered step records (`AutomationExecutionDetailResponse`).
- `GET /api/v1/executions/{execution_id}/steps`: Returns ordered `AutomationExecutionStepResponse` records including sanitized timing and bounded outputs.
- `POST /api/v1/executions/{execution_id}/resume`: Starts a `READY` run or resumes `AWAITING_APPROVAL` / `PAUSED` runs once approvals are decided.
- `POST /api/v1/executions/{execution_id}/cancel`: Requests cooperative cancellation, cancels unstarted steps, and preserves completed step outputs cleanly without fabricated rollbacks.
- `GET /api/v1/executions/{execution_id}/logs`: Returns paginated sanitized `ExecutionLog` entries associated with the execution's `task_id`.
- `POST /api/v1/executions/{execution_id}/retry`: Re-runs eligible non-destructive `FAILED` steps while blocking destructive, approval-gated, or policy-blocked operations with `403 RETRY_NOT_ALLOWED`.

Normalized execution error codes (`ErrorResponse.error`): `EXECUTION_NOT_FOUND`, `PLAN_NOT_FOUND`, `PLAN_NOT_VALIDATED`, `PLAN_ALREADY_RUNNING`, `EXECUTION_ALREADY_EXISTS`, `INVALID_EXECUTION_STATE`, `TOOL_NOT_FOUND`, `TOOL_DISABLED`, `AUTHORIZATION_FAILED`, `APPROVAL_REQUIRED`, `APPROVAL_INVALID`, `APPROVAL_ALREADY_CONSUMED`, `PARAMETER_VALIDATION_FAILED`, `DEPENDENCY_FAILED`, `STEP_EXECUTION_FAILED`, `EXECUTION_TIMEOUT`, `EXECUTION_CANCELLED`, `EXECUTION_INTERRUPTED`, `RETRY_NOT_ALLOWED`, and `POLICY_BLOCKED`.

---

## 11. Windows Inspection & Catalog Endpoints (`/api/v1/windows`)

All Windows launches, window close actions, and file moves still execute strictly through `ToolRegistry.execute_authorized()` via `/api/v1/tools/{name}/execute` or `/api/v1/executions`. `/api/v1/windows` provides read-only discovery/state inspection and validated custom-app registration:

- `GET /api/v1/windows/session`: Returns host platform compatibility, interactive desktop session availability, and virtual screen bounds.
- `GET /api/v1/windows/applications?refresh=false`: Lists curated, discovered, and custom Windows applications with live process-running PIDs.
- `POST /api/v1/windows/applications/refresh`: Refreshes bounded App Paths & Start Menu `.lnk` discovery and broadcasts `windows.application_discovered`.
- `POST /api/v1/windows/applications/custom` (`201 Created`): Validates `.exe` policy (no shells/scripts/ADS) and registers a custom application.
- `DELETE /api/v1/windows/applications/custom/{app_id}` (`204 No Content`): Removes a custom application registration.
- `GET /api/v1/windows/windows?title_contains=&process_name=`: Enumerates visible non-protected desktop windows (`hwnd`, `title`, `pid`, `process_name`, `state`, `is_foreground`, `is_elevated`, `is_protected`).
- `GET /api/v1/windows/filesystem/summary?path=.`: Returns confined workspace directory statistics, extension breakdown, and categories.

Phase 7 normalized error codes (`ErrorResponse.error`): `UNSUPPORTED_PLATFORM`, `APPLICATION_NOT_FOUND`, `APPLICATION_NOT_REGISTERED`, `EXECUTABLE_NOT_FOUND`, `APPLICATION_LAUNCH_FAILED`, `WINDOW_NOT_FOUND`, `WINDOW_IDENTITY_CHANGED`, `WINDOW_OPERATION_FAILED`, `DESKTOP_SESSION_UNAVAILABLE`, `INPUT_VALIDATION_FAILED`, `INVALID_SCREEN_COORDINATES`, `PROTECTED_PROCESS`, `PROCESS_NOT_FOUND`, `PROCESS_ACCESS_DENIED`, `FILESYSTEM_ACCESS_DENIED`, `DIRECTORY_NOT_FOUND`, `FILE_OPERATION_CONFLICT`, and `OPERATION_CANCELLED`.

---

## 12. Managed Playwright Browser Inspection, Sessions & Artifacts (`/api/v1/browser`)

All browser navigation, page inspections, form fills, submission clicks, screenshots, and downloads executed through tools go strictly through `PermissionManager` -> `ToolRegistry.execute_authorized()` via `/api/v1/tools/{name}/execute` or `/api/v1/executions`. `/api/v1/browser` provides isolated Chromium session lifecycle management, untrusted-marked inspection snapshots, and confined artifacts:

- `GET /api/v1/browser/sessions`: Lists managed Chromium sessions and open tab metadata without exposing cookies or tokens.
- `POST /api/v1/browser/sessions` (`201 Created`): Launches an isolated non-persistent Chromium session (`headless=false` rejected unless `BROWSER_ALLOW_VISIBLE_MODE=true`).
- `GET /api/v1/browser/sessions/{session_id}`: Inspects metadata and active pages for one managed browser session.
- `DELETE /api/v1/browser/sessions/{session_id}`: Closes all tabs, browser context, and Chromium process for the session.
- `POST /api/v1/browser/sessions/{session_id}/pages` (`201 Created`): Opens a new tab within the session (validating any initial `url` against `BrowserSecurityService`).
- `POST /api/v1/browser/sessions/{session_id}/pages/{page_id}/activate`: Switches the active tab inside the session.
- `DELETE /api/v1/browser/sessions/{session_id}/pages/{page_id}`: Closes the specified tab inside the session.
- `GET /api/v1/browser/sessions/{session_id}/content?page_id=`: Extracts bounded visible text, headings, links, buttons, and form structure marked with `untrusted_source: true` and password/hidden field exclusions.
- `GET /api/v1/browser/artifacts`: Lists saved screenshots and approved downloads in `storage/browser/`.
- `GET /api/v1/browser/artifacts/{kind}/{filename}`: Streams confined raster screenshots inline or serves approved download artifacts with `Content-Disposition: attachment` (blocking path traversal).

Phase 8 normalized error codes (`ErrorResponse.error`): `BROWSER_UNAVAILABLE`, `PLAYWRIGHT_NOT_INSTALLED`, `BROWSER_BINARY_NOT_FOUND`, `SESSION_NOT_FOUND`, `SESSION_LIMIT_REACHED`, `SESSION_DISCONNECTED`, `PAGE_NOT_FOUND`, `NAVIGATION_BLOCKED`, `INVALID_URL`, `PRIVATE_NETWORK_BLOCKED`, `REDIRECT_BLOCKED`, `NAVIGATION_TIMEOUT`, `ELEMENT_NOT_FOUND`, `ELEMENT_AMBIGUOUS`, `ELEMENT_NOT_VISIBLE`, `ELEMENT_DISABLED`, `INTERACTION_FAILED`, `APPROVAL_REQUIRED`, `DOWNLOAD_BLOCKED`, `DOWNLOAD_TOO_LARGE`, `UNSUPPORTED_FILE_TYPE`, `SCREENSHOT_FAILED`, and `BROWSER_OPERATION_CANCELLED`.

---

## 13. Scheduling & Recurring Workflows (`/api/v1/schedules`)

All scheduled automations execute exclusively through `ScheduleExecutor -> AutomationEngine -> ExecutionManager -> StepExecutor -> ToolRegistry.execute_authorized()` (cloning fresh per-occurrence `AIPlan` records and revalidating live permissions/tools). Never allows raw unvalidated tool bypass or auto-approval:

- `POST /api/v1/schedules` (`201 Created`): Creates and registers an `ACTIVE` one-time (`date`), interval (`interval`), or `cron` schedule bound to an eligible `AIPlan` or `Workflow` with timezone, DST, misfire, approval, and safe retry policies.
- `GET /api/v1/schedules`: Lists schedules filtered optionally by `status` or `trigger_type` along with dashboard summary metrics (`summary`).
- `POST /api/v1/schedules/validate`: Validates trigger configuration, IANA timezone, and DST policy and previews up to 20 upcoming UTC & local occurrences without persisting.
- `POST /api/v1/schedules/propose`: Uses the configured free AI provider to extract a natural-language schedule draft, validate the trigger & candidate `AIPlan`, and preview 5 runs (`requires_confirmation=true`, never persists a schedule).
- `POST /api/v1/schedules/confirm` (`201 Created`): Persists and registers a proposed schedule strictly when `confirmed=true`.
- `GET /api/v1/schedules/executions`: Paginated cross-schedule execution history (including preserved orphaned history records where the source schedule was deleted).
- `POST /api/v1/schedules/trigger-due`: Evaluates due active schedules through `MisfireHandler` and `ScheduleExecutor` (`AutomationEngine`).
- `GET /api/v1/schedules/{schedule_id}`: Retrieves schedule configuration, status, error note, and local next-run formatting.
- `PUT /api/v1/schedules/{schedule_id}`: Updates editable trigger/timezone/policy fields and refreshes the active APScheduler job.
- `POST /api/v1/schedules/{schedule_id}/pause|resume|enable|disable|cancel`: Executes validated lifecycle transitions and synchronizes APScheduler job registration.
- `POST /api/v1/schedules/{schedule_id}/trigger`: Triggers one immediate occurrence through `AutomationEngine` with full live revalidation.
- `DELETE /api/v1/schedules/{schedule_id}`: Deletes the `Schedule` definition while detaching (`schedule_id -> NULL`) and preserving `ScheduleExecution` and `AutomationExecution` audit history.
- `GET /api/v1/schedules/{schedule_id}/executions`: Lists execution attempts, retries, misfires, and outcomes for one schedule.
- `GET /api/v1/schedules/{schedule_id}/next-run`: Computes UTC & local upcoming execution timestamps for a schedule.

Phase 9 normalized error codes (`ErrorResponse.error`): `SCHEDULE_NOT_FOUND`, `DUPLICATE_SCHEDULE_NAME`, `INVALID_TRIGGER_CONFIGURATION`, `INVALID_CRON_EXPRESSION`, `INVALID_TIMEZONE`, `AMBIGUOUS_LOCAL_TIME`, `NONEXISTENT_LOCAL_TIME`, `FREQUENCY_LIMIT_EXCEEDED`, `INVALID_SCHEDULE_TRANSITION`, `PLAN_NOT_ELIGIBLE`, `EXECUTION_ALREADY_CLAIMED`, `SCHEDULER_ALREADY_RUNNING`, `SCHEDULER_UNAVAILABLE`, `RETRY_EXHAUSTED`, and `APPROVAL_EXPIRED`.

---

## 14. External Integrations & Connected Services (`/api/v1/integrations`)

All mutating Gmail, Google Calendar, and GitHub actions enforce centralized `PermissionManager` checks, single-use `Approval` verification, and execution strictly via `ToolRegistry.execute_authorized()`. No endpoint or response ever returns access tokens, refresh tokens, or client secrets:

- `GET /api/v1/integrations`: Lists supported providers (`gmail`, `google_calendar`, `github`), OAuth environment readiness, least-privilege scopes, available tool names, and non-secret account metadata.
- `GET /api/v1/integrations/connections/{connection_id}`: Retrieves connection metadata and sync stream cursors for one account.
- `GET /api/v1/integrations/{provider}`, `GET /api/v1/integrations/{provider}/status`, `GET /api/v1/integrations/{provider}/health`: Inspects provider account status and executes live health probes.
- `GET /api/v1/integrations/oauth/{provider}/authorize`, `POST /api/v1/integrations/oauth/{provider}/start`: Generates OAuth authorization URLs with PKCE S256 and single-use CSRF `state`.
- `POST /api/v1/integrations/oauth/{provider}/callback`, `GET /api/v1/integrations/oauth/{provider}/callback`: Verifies single-use state & origin (blocking replay with `409 OAUTH_STATE_REPLAYED`), exchanges authorization code, stores tokens in encrypted DPAPI vault, and upserts `IntegrationConnection`.
- `POST /api/v1/integrations/{provider}/reconnect`, `POST /api/v1/integrations/oauth/{provider}/revoke/{connection_id}`, `DELETE /api/v1/integrations/{provider}/connections/{connection_id}`: Re-authenticates, revokes tokens upstream, and deletes encrypted vault secrets cleanly.
- **Gmail**: `GET /api/v1/integrations/gmail/messages`, `GET /api/v1/integrations/gmail/messages/search?q=`, `GET /api/v1/integrations/gmail/messages/{message_id}`, `GET /api/v1/integrations/gmail/threads/{thread_id}`, `GET /api/v1/integrations/gmail/labels`, `POST /api/v1/integrations/gmail/drafts`, `POST /api/v1/integrations/gmail/messages/send` (`APPROVAL_REQUIRED` without valid `approval_id`).
- **Google Calendar**: `GET /api/v1/integrations/google_calendar/calendars`, `GET /api/v1/integrations/google_calendar/events`, `GET /api/v1/integrations/google_calendar/free-time`, `GET /api/v1/integrations/google_calendar/events/{event_id}`, `POST /api/v1/integrations/google_calendar/events`, `PATCH /api/v1/integrations/google_calendar/events/{event_id}`, `DELETE /api/v1/integrations/google_calendar/events/{event_id}` (writes enforce `APPROVAL_REQUIRED`).
- **GitHub**: `GET /api/v1/integrations/github/repositories`, `GET /api/v1/integrations/github/repositories/{owner}/{repo}`, `GET /api/v1/integrations/github/repositories/{owner}/{repo}/issues`, `POST|PATCH /api/v1/integrations/github/repositories/{owner}/{repo}/issues*`, `POST /api/v1/integrations/github/repositories/{owner}/{repo}/issues/{issue_number}/comments`, `GET /api/v1/integrations/github/repositories/{owner}/{repo}/pulls`, `GET /api/v1/integrations/github/repositories/{owner}/{repo}/pulls/{pr_number}` (issue/comment writes enforce `APPROVAL_REQUIRED`).

Phase 10 normalized error codes (`ErrorResponse.error`): `INTEGRATION_NOT_FOUND`, `PROVIDER_NOT_SUPPORTED`, `CONNECTION_NOT_FOUND`, `ACCOUNT_OWNERSHIP_MISMATCH`, `OAUTH_NOT_CONFIGURED`, `INVALID_OAUTH_STATE`, `OAUTH_STATE_REPLAYED`, `OAUTH_ORIGIN_MISMATCH`, `OAUTH_EXCHANGE_FAILED`, `TOKEN_EXPIRED`, `TOKEN_REVOKED`, `INSUFFICIENT_SCOPES`, `RATE_LIMIT_EXCEEDED`, `QUOTA_EXCEEDED`, `PROVIDER_UNAVAILABLE`, `NETWORK_TIMEOUT`, `RESOURCE_NOT_FOUND`, `PERMISSION_DENIED`, `INVALID_REQUEST`, and `DUPLICATE_OPERATION_PREVENTED`.

---

## 15. Memory System (`/api/v1/memory`) & Workflow Intelligence (`/api/v1/workflow-intelligence`)

### Memory Endpoints (`/api/v1/memory`)
- `GET /api/v1/memory`: Paginated memory listing filterable by `category`, `approved`, `archived`, `important`, `include_expired`, and `q`.
- `POST /api/v1/memory` (`201 Created`): Creates a validated, secret-scanned, duplicate-checked memory record (`422 SENSITIVE_CONTENT_BLOCKED`, `409 DUPLICATE_MEMORY`).
- `GET /api/v1/memory/categories`: Returns memory categories, active/pending/archived counts, and strictly isolated `system_knowledge`.
- `GET /api/v1/memory/search?q=`: Deterministic multi-factor ranked retrieval over non-archived, non-expired, user-approved memories (logging non-content `MemoryAccessLog`).
- `GET /api/v1/memory/statistics`: Inventory counters across categories, expiration, importance, and approval queues.
- `GET|PUT /api/v1/memory/settings`: Reads and persists memory configuration (`memory.enabled`, `memory.auto_extract_enabled`, `memory.temporary_ttl_seconds`, `memory.retention_days`, `memory.require_approval_for_persistent`) in `AppSetting`.
- `POST /api/v1/memory/extract`: Controlled extraction from `conversation_id` or `execution_id` holding persistent facts pending user approval.
- `POST /api/v1/memory/cleanup`: Purges expired temporary memories immediately.
- `DELETE /api/v1/memory/temporary?confirm=true`: Clears temporary context memories when explicitly confirmed (`403 MEMORY_APPROVAL_REQUIRED` otherwise).
- `POST /api/v1/memory/clear-all`: Erases all memories + access logs strictly when `confirm=true` and `confirmation_phrase="CLEAR ALL MEMORIES"`.
- `GET /api/v1/memory/{memory_id}`, `PATCH /api/v1/memory/{memory_id}`, `DELETE /api/v1/memory/{memory_id}`, `POST /api/v1/memory/{memory_id}/archive`, `POST /api/v1/memory/{memory_id}/restore`: Detail inspection, editing, irreversible deletion, archival, and restoration.

Phase 11 Memory error codes: `MEMORY_NOT_FOUND`, `MEMORY_DISABLED`, `MEMORY_POLICY_DENIED`, `SENSITIVE_CONTENT_BLOCKED`, `DUPLICATE_MEMORY`, `INVALID_MEMORY_CATEGORY`, `MEMORY_APPROVAL_REQUIRED`, and `MEMORY_EXPIRED`.

### Workflow Intelligence Endpoints (`/api/v1/workflow-intelligence`)
- `GET /api/v1/workflow-intelligence/overview`: Combined analytics, detected patterns, recommendations, reusable workflows, and recent feedback.
- `POST /api/v1/workflow-intelligence/analyze`: Runs bounded batch pattern detection and grounded recommendation generation over recent executions.
- `GET /api/v1/workflow-intelligence/patterns`, `GET /api/v1/workflow-intelligence/patterns/{pattern_id}`: Inspects repeated execution patterns and observed metrics.
- `GET /api/v1/workflow-intelligence/recommendations`: Lists pending/accepted/dismissed grounded recommendations.
- `POST /api/v1/workflow-intelligence/recommendations/{recommendation_id}/accept`: Confirms a recommendation and creates a reusable `Workflow` without auto-running.
- `POST /api/v1/workflow-intelligence/recommendations/{recommendation_id}/dismiss`: Permanently dismisses a suggestion so it is not regenerated.
- `GET /api/v1/workflow-intelligence/feedback`, `POST /api/v1/workflow-intelligence/feedback` (`201 Created`): Collects execution feedback ratings without weakening security policies.
- `GET /api/v1/workflow-intelligence/analytics`: Execution success rates, tool frequencies, recurring failures, and feedback totals.
- `GET|POST /api/v1/workflow-intelligence/workflows`, `PATCH|DELETE /api/v1/workflow-intelligence/workflows/{workflow_id}`, `POST /api/v1/workflow-intelligence/workflows/{workflow_id}/run`: Manages saved reusable `Workflow` definitions and executes them strictly through `PlanValidator -> AutomationEngine`.




---

## 16. Phase 12 UI Conversation & Execution Cleanup Endpoints

- `POST /api/v1/conversations/{conversation_id}/clear`: Deletes chronological chat messages in a thread while preserving past `Task`, `AutomationExecution`, and `ExecutionLog` records. Returns `{"cleared": true, "conversation_id": "...", "deleted_messages": N}`.
- `DELETE /api/v1/conversations/{conversation_id}`: Deletes unexecuted conversation threads permanently (`deleted: true, archived: false`), or clears messages and marks the conversation `archived` when linked `AutomationExecution` history exists (`deleted: false, archived: true`).
- `DELETE /api/v1/executions/{execution_id}`: Deletes a terminal execution record (`COMPLETED`, `PARTIALLY_COMPLETED`, `FAILED`, `CANCELLED`, `BLOCKED`) while retaining `Task` and immutable `ExecutionLog` records. Active or waiting runs fail with `422 invalid_state_transition`.
