# Secure Automation Execution Guide (Phase 6)

Personal Automation Bot executes validated AI plans through a deterministic, security-controlled **Automation Execution Engine** (`backend/app/automation/`). The AI orchestration layer can understand instructions and propose plans, but **only** the execution engine can obtain sealed permissions and dispatch registered tools via `ToolRegistry.execute_authorized()`.

---

## 1. Execution Architecture

```text
Validated AIPlan (is_validated = true)
   │
   ▼
AutomationEngine (backend/app/automation/engine.py)
   ├── ExecutionManager      ──▶ 1:1 AutomationExecution + Task/TaskStep + atomic run lock
   ├── ExecutionValidator    ──▶ DAG/ref checks, live Tool.enabled & schema/policy revalidation
   ├── ExecutionScheduler    ──▶ Sequential dependency resolution & SKIPPED failure propagation
   ├── StepExecutor          ──▶ Safe output refs -> PermissionManager -> ToolRegistry.execute_authorized
   ├── ExecutionCancellation ──▶ Cooperative thread-safe stop tokens (no fabricated rollbacks)
   └── ExecutionEventManager ──▶ Sanitized execution.* WebSocket broadcasts + AuditManager logs
```

---

## 2. State Machines

### `ExecutionStatus`
`CREATED` → `VALIDATING` → `READY` → `RUNNING` → `{COMPLETED, PARTIALLY_COMPLETED, FAILED, BLOCKED, AWAITING_APPROVAL, PAUSED, CANCELLING, CANCELLED}`

### `ExecutionStepStatus`
`PENDING` → `VALIDATING` → `{AWAITING_APPROVAL, READY, BLOCKED, FAILED, CANCELLED}` → `RUNNING` → `{SUCCEEDED, FAILED, BLOCKED, CANCELLED}`  
Unstarted steps whose prerequisite dependencies failed, blocked, skipped, or cancelled transition directly to `SKIPPED`.

---

## 3. Mandatory Security Controls

1. **Zero AI Tool Bypass**: `backend/app/ai/` has no imports of `app.automation`, `app.tools`, or `execute_authorized`.
2. **No Raw Tool Payload Execution**: `POST /api/v1/executions` accepts only a persisted `plan_id` (`extra="forbid"` rejects raw `tool_name` / `parameters` bypass payloads with `422`).
3. **Just-in-Time Revalidation**: Before every step executes, `ExecutionValidator.revalidate_step()` rechecks live `ToolRegistry` existence, database `enabled` flags, parameter schemas, and `PolicyEngine` rules.
4. **Strict Dependency Output References**: Parameter templates (`{{step_1.data.path}}`) are resolved only against steps listed explicitly in `depends_on`, disallowing Python `eval`/`exec`, arbitrary expressions, or private/dunder attribute traversal.
5. **Single-Use Approval Binding**: High/critical-risk steps pause in `AWAITING_APPROVAL` and create a persistent `Approval` tied to `(execution.task_id, step.task_step_id, action_type, target, parameters_snapshot)`. `PermissionManager.authorize_tool_execution()` verifies task/step ownership and atomically marks `consumed_at` so approvals cannot be replayed or swapped.
6. **Bounded Redacted Persistence**: Step outputs are sanitized recursively (`sanitize_payload_for_audit` + `redact_sensitive_text`) and bounded to `32,768` bytes.

---

## 4. Cancellation, Retry Safety & Startup Recovery

- **Cancellation (`POST /api/v1/executions/{id}/cancel`)**: Signals cooperative cancellation, cancels unstarted pending/ready/awaiting steps (`CANCELLED`), preserves previously completed `SUCCEEDED` results accurately, and never claims a destructive step was rolled back unless reversed.
- **Safe Retry (`POST /api/v1/executions/{id}/retry`)**: Re-runs `FAILED` read-only/non-destructive steps (`retry_count += 1`) while blocking destructive, approval-gated, or `POLICY_BLOCKED` steps with `403 RETRY_NOT_ALLOWED`.
- **Startup Recovery**: On backend startup (`core/lifecycle.py`), `AutomationEngine.recover_interrupted_executions()` marks mid-flight `RUNNING`/`VALIDATING` steps `FAILED` (`EXECUTION_INTERRUPTED`), reconciles `CANCELLING` runs as `CANCELLED`, clears stale locks, preserves completed steps, and never blindly re-runs interrupted operations.

---

## 5. Desktop Execution Workspace & Endpoints

- Destructive/high-risk steps (`file_writer:overwrite`, `file_manager:copy|move|delete`, `directory_manager:delete`, `process_manager:terminate`, `windows_windows:close`, `windows_input:*`, `filesystem_organizer:*`, `browser_download`, submission-intent `browser_click` / `browser_press_key`, **`gmail_send_message`**, **`gmail_trash_message`**, **`calendar_create_event|update_event|delete_event`**, **`github_create_issue|update_issue|add_issue_comment|create_pr_review`**, and **`github_merge_pull_request`**) pause in `AWAITING_APPROVAL` and cannot bypass single-use approvals or silent retry restrictions.
- Desktop UI (`Assistant` + `PlanPreview`, `Desktop & Files`, `Browser`, `Scheduler`, & `Integrations`): Shows **Start Execution** only when backend confirmation (`is_validated && status in ('validated', 'awaiting_approval')`) passes, renders monochrome step status, progress bar, step timing/output inspection, inline `ApprovalDialog` review + resume, safe retry, cancellation confirmation, audit logs, and conversation execution history.
- See [WINDOWS_AUTOMATION_GUIDE.md](WINDOWS_AUTOMATION_GUIDE.md), [BROWSER_AUTOMATION_GUIDE.md](BROWSER_AUTOMATION_GUIDE.md), [SCHEDULER_GUIDE.md](SCHEDULER_GUIDE.md), and [INTEGRATIONS_GUIDE.md](INTEGRATIONS_GUIDE.md) for Phases 7–10 tool and integration specifics.
- Scheduled workflows (Phase 9) never execute tools directly; `ScheduleExecutor` clones fresh per-occurrence validated `AIPlan` records, applies approval/misfire/claim policies, and dispatches strictly through `AutomationEngine.create_execution(..., auto_start=True)`.
- Reusable workflows saved by **Workflow Intelligence** (Phase 11) execute identically through `WorkflowTemplateService -> PlanValidator -> AutomationEngine`, and terminal execution hooks update grounded `WorkflowPattern` analytics and candidate memory extraction without ever weakening approval gates or blocking completed executions (see [MEMORY_AND_WORKFLOW_INTELLIGENCE_GUIDE.md](MEMORY_AND_WORKFLOW_INTELLIGENCE_GUIDE.md)).
- REST endpoints (`/api/v1/executions`): `POST ""`, `GET ""`, `GET /{id}`, `GET /{id}/steps`, `POST /{id}/resume`, `POST /{id}/cancel`, `GET /{id}/logs`, `POST /{id}/retry`.
