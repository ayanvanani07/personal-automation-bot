# Phase 9 — Scheduling & Recurring Workflows Guide

Personal Automation Bot provides a persistent, timezone-aware, security-gated scheduling subsystem (`backend/app/scheduling/`) backed by **APScheduler (`AsyncIOScheduler`)**, SQLite/Alembic persistence (`schedules`, `schedule_executions`), and the **Phase 6 Automation Execution Engine**.

---

## 1. Architecture & Non-Bypassable Execution Path

Every scheduled workflow strictly reuses the full security and execution stack:

```text
APScheduler / TriggerDue / Manual Run
   │
   ▼
ScheduleExecutor (transactional claim_key lock)
   │
   ├── ScheduleValidator.validate_snapshot_live()   ──▶ live Tool.enabled + PolicyEngine checks
   ├── ScheduleApprovalPolicy evaluation            ──▶ SKIP_IF_APPROVAL_REQUIRED or WAIT_FOR_APPROVAL
   ├── Fresh 1:1 occurrence AIPlan clone            ──▶ unique AutomationExecution.plan_id
   ▼
AutomationEngine.create_execution(auto_start=True)
   └── ExecutionManager -> ExecutionValidator -> ExecutionScheduler -> StepExecutor
       └── PermissionManager.authorize_tool_execution() -> ToolRegistry.execute_authorized()
```

No scheduler module ever imports or calls `ToolRegistry.execute_authorized()` directly, nor creates an alternate execution path.

---

## 2. Supported Trigger Types, Timezones & DST Policies

1. **One-Time (`date`)**: `{ "run_at": "ISO-8601 datetime" }`. Automatically transitions to `COMPLETED` (`enabled = false`, `next_run_at = null`) once finished.
2. **Interval (`interval`)**: `{ "seconds": 0, "minutes": 15, "hours": 0, "days": 0, "start_date"?, "end_date"? }`. Enforces `SCHEDULER_MIN_INTERVAL_SECONDS` (default `60s`).
3. **Cron (`cron`)**: `{ "cron_expression": "0 9 * * 1-5" }` (standard 5-field crontab) or field-level cron parts (`minute`, `hour`, `day`, `month`, `day_of_week`), plus optional `start_date`/`end_date`. Enforces minimum interval frequency.

### Timezone & Daylight-Saving Handling
- All persisted database timestamps are stored in UTC (`UTCDateTime`).
- Schedules carry explicit IANA timezone names (e.g., `America/New_York`, `UTC`, `Asia/Kolkata`).
- Ambiguous fall-back folds (e.g., `01:30` occurring twice) and nonexistent spring-forward gaps (e.g., `02:30` skipped) resolve deterministically via `dst_policy`:
  - `EARLIER` (default): resolve to the first UTC occurrence / pre-gap valid instant.
  - `LATER`: resolve to the second UTC occurrence / post-gap valid instant.
  - `SKIP`: skip ambiguous/nonexistent local wall-clock moments safely.
  - `RAISE`: reject ambiguous/nonexistent moments with `422 NONEXISTENT_LOCAL_TIME` / `AMBIGUOUS_LOCAL_TIME`.

---

## 3. Approval-Aware Scheduling

1. **`WAIT_FOR_APPROVAL` (Default)**:
   - When an occurrence reaches high/critical-risk steps, `AutomationEngine` creates single-use `Approval` records (with `expires_at` computed from `SCHEDULER_APPROVAL_EXPIRATION_SECONDS`, default `3600s`) and pauses `ScheduleExecution` in `AWAITING_APPROVAL`.
   - Expired approvals are automatically transitioned to `expired` and denied when reviewed.
   - Approving an occurrence clears only that single occurrence (`Approval.consumed_at`); future occurrences always require new approval.
2. **`SKIP_IF_APPROVAL_REQUIRED`**:
   - Pre-execution live revalidation detects approval requirements before starting execution, records `ScheduleExecution.execution_status = SKIPPED`, emits `schedule.execution_skipped`, and advances `next_run_at` cleanly.

---

## 4. Misfire Policies, Duplicate Claims, Safe Retries & Restart Recovery

- **Transactional Claiming**: Every fired or catch-up occurrence inserts `ScheduleExecution` with unique `claim_key = "<schedule_id>:<unix_ts>"`. Concurrent/duplicate attempts hit `IntegrityError`, roll back cleanly, and skip duplicate execution.
- **Misfire Policies** (`MisfireHandler`):
  - `SKIP` (default): record missed occurrence (`SKIPPED`, `is_misfire=true`) and advance `next_run_at`.
  - `RUN_ONCE_AFTER_RESTART`: run at most **one** catch-up occurrence regardless of how many ticks elapsed (zero post-restart execution bursts).
  - `RUN_IF_WITHIN_GRACE_PERIOD`: run once if `(now - scheduled_time) <= grace_period_seconds`, otherwise record `SKIPPED`.
- **Restart Recovery (`RecoveryManager`)**: On backend startup, any stale `CLAIMED` / `RUNNING` / `RETRYING` records are marked `FAILED` (`recovery_reason = "Interrupted by application shutdown before completion."`), active due schedules are evaluated once through `MisfireHandler`, and a process-wide guard prevents duplicate `SchedulerManager` instances (`409 SCHEDULER_ALREADY_RUNNING`).
- **Bounded Retries**: Up to `max_retries` (0–5) with exponential backoff `min(3600, retry_backoff_seconds * 2^(attempt-1))`, strictly permitted only when all live steps remain non-destructive and do not require approval; permissions and tool enablement are revalidated before every retry.

---

## 5. Natural-Language AI Scheduling (`/api/v1/schedules/propose` & `/confirm`)

- Calls the selected zero-cost AI provider (`ModelRouter`, Ollama default) + `AIOrchestrator.generate_plan()` to extract trigger type/config, validate timezone & upcoming 5 runs, and server-validate the candidate `AIPlan`.
- `POST /propose` never persists or activates any `Schedule`. Creation requires an explicit user request to `POST /api/v1/schedules/confirm` with `confirmed: true`.

---

## 6. Desktop Workspace (`Scheduler`) & Audit Retention

- Built in strict monochrome design tokens (`desktop/src/pages/Scheduler/Scheduler.tsx` & `Scheduler.css`).
- Includes summary KPI cards, **Schedules & Upcoming** (Pause, Resume, Enable, Disable, Run Now, Cancel, Delete, next-5 preview inspector), **Schedule Builder**, **AI Schedule Assistant** (Preview + Confirm), **Execution History** (with inline `<ApprovalDialog />` review + resume), and live `schedule.*` WebSocket updates.
- Deleting a `Schedule` sets `schedule_executions.schedule_id = NULL` while preserving `schedule_name`, `execution_id`, and all underlying `AutomationExecution` / `ExecutionLog` records.
