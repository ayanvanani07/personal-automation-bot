# Implementation Roadmap

## Phase 1 — Master Foundation *(Complete)*

- Monorepo directory structure for `desktop/`, `backend/`, `storage/`, `scripts/`, and `docs/`
- Electron main process, window lifecycle, backend supervisor, allowlisted IPC handlers, and hardened sandboxed preload bridge
- React 18 + Vite + TypeScript frontend shell, plain CSS foundation, centralized API client, and Dashboard system readiness view
- FastAPI application factory, Pydantic settings, logging, lifespan lifecycle, `/api/v1/health`, and `/api/v1/system/status`
- Windows PowerShell automation scripts and initial test setup

---

## Phase 2 — Backend Infrastructure, Database & Monochrome Design System *(Complete)*

- SQLAlchemy 2.x typed ORM architecture (`UTCDateTime`, UUID primary keys, SQLite WAL + FK pragmas, `session_scope()`)
- 10 foundational models: `AppSetting`, `Conversation`, `Message`, `Task`, `TaskStep`, `Approval`, `ExecutionLog`, `Tool`, `Workflow`, `Schedule`
- Alembic integration (`alembic.ini`, `env.py`, initial migration, safe pre-Alembic database migration bridging)
- Pydantic v2 schemas (`common`, `settings`, `conversation`, `task`, `approval`, `tool`, `automation`)
- Reusable service layer (`settings_service`, `conversation_service`, `task_service`) with status transition validation and secret-key protection
- REST endpoints for settings, conversations, messages, and tasks with pagination, filtering, `404`/`422` handling, and request correlation logging
- Official dark monochrome design system (`#111111`–`#292929`, `#FFFFFF`, `#A0A0A0`, `#666666`, `#333333`, `#DC4545`) and self-hosted `Poppins`, `Inter`, and `JetBrains Mono` fonts
- Comprehensive unit, integration, migration, and API test suite + documentation (`DATABASE_DESIGN.md`, `API_DOCUMENTATION.md`, `SECURITY.md`)

---

## Phase 3 — Security, Approvals, Tool Registry & Settings UI *(Complete)*

- Implemented `backend/app/security/` (`policy_engine.py`, `risk_classifier.py`, `permission_manager.py`, `approval_manager.py`, `credential_manager.py`, `audit_manager.py`) and `core/security.py`
- Completed Phase 3.1 Security Review: authorization-versus-execution separation (`ExecutionAuthorization`), atomic single-use `Approval.consumed_at`, Windows path hardening, and immutable tool metadata updates
- Implemented `tools/base/` (`ToolInterface`, `ToolContext`, `ToolResult`) and `tools/registry.py`
- Implemented confined filesystem (`tools/filesystem/`) and `psutil` system monitoring (`tools/system/`) tools
- Implemented `backend/app/events/` (`EventManager`, `WebSocketManager`, `/ws`) and `desktop/src/services/websocket/websocket-client.ts`
- Built monochrome desktop `ApprovalDialog`, `ConfirmDialog`, `Toast`, `ErrorBoundary`, `LoadingScreen`, `Approvals`, `Tools`, and `Settings` pages

---

## Phase 4 — Free AI Providers & Provider Abstraction *(Complete)*

- Implemented provider-independent abstraction layer in `backend/app/ai/` (`base.py`, `models.py`, `schemas.py`, `exceptions.py`, `configuration.py`, `response_normalizer.py`, `provider_registry.py`, `provider_factory.py`, `provider_manager.py`)
- Implemented local **Ollama** adapter (`providers/ollama/`) with `psutil` hardware-aware model advice, local-only tag enforcement, explicit-consent model pulls, unary/streaming chat, and JSON schema outputs
- Implemented optional **Google Gemini Free Tier** adapter (`providers/gemini/`) with Windows DPAPI key injection via `x-goog-api-key`, curated Free Tier model filtering, SSE streaming, structured JSON outputs, and normalized rate-limit/quota handling without paid fallback
- Added `ai_provider_configs` ORM model + Alembic migration `7473921755db`, `/api/v1/ai/*` endpoints, `ai.*` WebSocket events, monochrome `AIProviderSettings` UI inside `Settings`, and [AI_PROVIDER_GUIDE.md](AI_PROVIDER_GUIDE.md)

---

## Phase 5 — AI Orchestration, Intent Understanding & Structured Planning *(Complete)*

- Implemented modular AI orchestration layer in `backend/app/ai/orchestration/` (`orchestrator.py`, `intent_classifier.py`, `context_builder.py`, `prompt_manager.py`, `planner.py`, `plan_validator.py`, `response_generator.py`, `model_router.py`, `conversation_manager.py`, `tool_discovery.py`, `ports.py`, `schemas.py`, `exceptions.py`)
- Connected read-only orchestration ports (`backend/app/services/orchestration_ports.py`) to `ToolRegistry` and `PermissionManager` (`RiskClassifier` + `PolicyEngine`) so risks and approval policies are always recalculated server-side with zero execution access
- Added `AIPlan` (`ai_plans`) and `AIPlanStep` (`ai_plan_steps`) ORM models + Alembic migration `1281803e2bc4`, orchestration REST endpoints (`/understand`, `/plan`, `/chat`, `/conversations/{id}/continue`, `/plans/*`), and `ai.*` orchestration WebSocket events
- Built monochrome desktop **Assistant** and **PlanPreview** workspace (`desktop/src/pages/Assistant/` & `desktop/src/features/assistant/`) and documented in [AI_ORCHESTRATION_GUIDE.md](AI_ORCHESTRATION_GUIDE.md)

---

## Phase 6 — Secure Automation Execution Engine *(Complete)*

- Implemented `backend/app/automation/` (`engine.py`, `execution_manager.py`, `execution_scheduler.py`, `step_executor.py`, `execution_validator.py`, `execution_context.py`, `execution_state.py`, `execution_cancellation.py`, `execution_events.py`, `execution_result.py`, `exceptions.py`, and `services/`)
- Enforced strict Phase 3.1 security boundaries (`PermissionManager.authorize_tool_execution`, atomic single-use `Approval` verification + consumption tied to exact execution tasks/steps, `ToolRegistry.execute_authorized`, per-step revalidation, and safe dependency-only `{{step_id.path}}` output passing)
- Added `AutomationExecution` (`automation_executions`) and `AutomationExecutionStep` (`automation_execution_steps`) ORM models + Alembic migration `a6a013358e0e`, startup crash recovery (`recover_interrupted_executions`), `/api/v1/executions/*` API endpoints, and `execution.*` WebSocket events
- Extended monochrome desktop **Assistant** & **PlanPreview** workspace with backend-gated **Start Execution**, inline `ApprovalDialog` review + resume, step progress/timing/output inspection, cooperative cancellation, safe retry controls, audit logs, and execution history; documented in [AUTOMATION_EXECUTION_GUIDE.md](AUTOMATION_EXECUTION_GUIDE.md)

---

## Phase 7 — Advanced Filesystem & Windows Desktop Automation *(Complete)*

- Implemented `backend/app/tools/windows/` (`application_catalog.py`, `application_launcher.py`, `explorer_manager.py`, `window_inspector.py`, `window_manager.py`, `keyboard_controller.py`, `mouse_controller.py`, `desktop_session.py`, `process_inspector.py`, `system_controller.py`, `_lnk_parser.py`, `windows_tools.py`, `schemas.py`, `exceptions.py`) with platform-safe guards
- Added `filesystem_inspector`, disabled-by-default high-risk `filesystem_organizer`, `windows_apps`, `windows_windows`, and disabled-by-default high-risk `windows_input` to `ToolRegistry`, and expanded `system_info`, `resource_monitor`, and `process_manager`
- Added `WindowsApplicationDefinition` (`windows_application_definitions`) + Alembic migration `10b1c2cef487` (updating `tools.category`), enabled `OPEN_APPLICATION` planning in `ToolDiscoveryService`, exposed `/api/v1/windows/*` inspection/custom-app endpoints + `windows.*`/`filesystem.*`/`process.*` WebSocket events, built monochrome **Desktop & Files (`Automations`)** workspace, and documented in [WINDOWS_AUTOMATION_GUIDE.md](WINDOWS_AUTOMATION_GUIDE.md)

---

## Phase 8 — Advanced Browser Automation with Playwright *(Complete)*

- Implemented `backend/app/tools/browser/` (`browser_manager.py`, `browser_factory.py`, `browser_context.py`, `browser_security.py`, `browser_session.py`, `browser_registry.py`, `navigation.py`, `page_inspector.py`, `element_locator.py`, `interaction.py`, `screenshot_manager.py`, `download_manager.py`, `browser_storage.py`, `browser_events.py`, `browser_tools.py`, `schemas.py`, `exceptions.py`) backed by thread-safe `PlaywrightActorRuntime` and isolated non-persistent Chromium contexts
- Registered 25 Playwright tools across session lifecycle, SSRF-guarded navigation, prompt-injection-neutralized inspection, approval-gated form/click interaction, confined screenshots, and approved downloads (`ToolRegistry` total: 38 tools)
- Added `BrowserSessionRecord` (`browser_sessions`) + Alembic migration `24add0eb33ca`, activated `OrchestrationIntent.BROWSER_TASK` in `ToolDiscoveryService` and multi-step `session_id` dependency planning in `PlanValidator`, exposed `/api/v1/browser/*` + 16 `browser.*` WebSocket events, built monochrome **Browser** workspace UI, and documented in [BROWSER_AUTOMATION_GUIDE.md](BROWSER_AUTOMATION_GUIDE.md)

---

## Phase 9 — Scheduling & Recurring Workflows *(Complete)*

- Implemented modular scheduling subsystem in `backend/app/scheduling/` (`scheduler_manager.py`, `schedule_service.py`, `schedule_executor.py`, `schedule_validator.py`, `trigger_manager.py`, `misfire_handler.py`, `recovery_manager.py`, `schedule_policy.py`, `schedule_events.py`, `schedule_ai.py`, `schemas.py`, `exceptions.py`) backed by `APScheduler` (`AsyncIOScheduler`) and Python `zoneinfo`
- Extended `Schedule` (`schedules`), `Approval.expires_at` (`approvals`), and created `ScheduleExecution` (`schedule_executions`, `ondelete: SET NULL`, unique `claim_key`) via Alembic migration `5111e9a51258`, preserving audit history even when a schedule is cancelled or deleted
- Enforced zero-bypass execution (`APScheduler -> ScheduleExecutor -> AutomationEngine -> ExecutionManager -> StepExecutor -> ToolRegistry.execute_authorized()`), cloning fresh per-occurrence validated `AIPlan` records and revalidating live tool states and security policies on every run and retry
- Implemented one-time (`date`), bounded-interval (`interval`), and 5-field `cron` triggers with IANA timezone conversion and deterministic DST policies (`EARLIER`, `LATER`, `SKIP`, `RAISE`), misfire handling (`SKIP`, `RUN_ONCE_AFTER_RESTART`, `RUN_IF_WITHIN_GRACE_PERIOD`), startup crash/missed-run recovery without bursts, and approval-aware policies (`WAIT_FOR_APPROVAL` + `SKIP_IF_APPROVAL_REQUIRED`)
- Added AI natural-language schedule proposal preview (`POST /api/v1/schedules/propose`) requiring explicit user confirmation (`POST /api/v1/schedules/confirm`), `/api/v1/schedules/*` endpoints, 13 `schedule.*` WebSocket events, monochrome desktop **Scheduler** workspace (`desktop/src/pages/Scheduler/`), and [SCHEDULER_GUIDE.md](SCHEDULER_GUIDE.md)

---

## Phase 10 — External Integrations & Connected Services *(Complete)*

- Implemented centralized integration subsystem in `backend/app/integrations/` (`integration_manager.py`, `integration_registry.py`, `integration_service.py`, `integration_config.py`, `integration_health.py`, `integration_events.py`, `oauth_manager.py`, `token_manager.py`, `credential_manager.py`, `schemas.py`, `exceptions.py`, plus `base/`, `gmail/`, `google_calendar/`, `github/`)
- Built official OAuth 2.0 flows (PKCE S256 + single-use CSRF state + callback origin verification + replay blocking + upstream revocation), rotating/encrypted token storage via the centralized Windows DPAPI `CredentialManager`, and automatic token refresh
- Registered 31 Gmail, Google Calendar, and GitHub tools in `ToolRegistry` (69 tools total) with deterministic risk classifications (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`), single-use approval gating, untrusted-content neutralization, conflict detection, rate-limit `Retry-After` handling on reads, and duplicate-write prevention
- Added `IntegrationConnection` & `IntegrationSyncState` ORM models + Alembic migration `e6d5701ecdb9`, activated `EMAIL_TASK`, `CALENDAR_TASK`, and `GITHUB_TASK` orchestration in `ToolDiscoveryService`/`PromptManager`, mounted `/api/v1/integrations/*` routes and 9 `integration.*` WebSocket events, built monochrome desktop **Integrations** workspace (`desktop/src/pages/Integrations/`), and documented setup in [INTEGRATIONS_GUIDE.md](INTEGRATIONS_GUIDE.md)

---

## Phase 11 — Memory System & Workflow Intelligence *(Complete)*

- Implemented modular memory subsystem in `backend/app/memory/` (`memory_manager.py`, `memory_service.py`, `memory_store.py`, `memory_retriever.py`, `memory_extractor.py`, `memory_ranker.py`, `memory_classifier.py`, `memory_validator.py`, `memory_policy.py`, `memory_events.py`, `memory_context.py`, `memory_decay.py`, `schemas.py`, `exceptions.py`) with SQLite-compatible multi-factor ranking, SHA-256 deduplication, secret/PII blocking, untrusted-source isolation, temporary TTL expiration, irreversible deletion, and separated read-only System Knowledge
- Implemented grounded workflow intelligence in `backend/app/workflow_intelligence/` (`workflow_analyzer.py`, `workflow_pattern_detector.py`, `workflow_optimizer.py`, `workflow_recommender.py`, `workflow_feedback.py`, `workflow_metrics.py`, `workflow_templates.py`, `schemas.py`, `exceptions.py`) detecting repeated tool sequences solely from real executions, creating non-duplicate recommendations requiring user confirmation, and executing saved reusable `Workflow` records exclusively through `PlanValidator -> AutomationEngine`
- Added `Memory`, `MemoryAccessLog`, `WorkflowPattern`, `WorkflowRecommendation`, and `WorkflowFeedback` ORM models + Alembic migration `4f5c5be70e7f`, wired bounded `<memory_context_data>` and `<workflow_context_data>` ports into `AIOrchestrator` (`PromptManager v1.1.0`) with strict current-instruction priority, added `/api/v1/memory/*` + `/api/v1/workflow-intelligence/*` routes, emitted 12 `memory.*`/`workflow.*` WebSocket events, built monochrome **Memory** and **Intelligence (`WorkflowIntelligence`)** desktop workspaces, and documented in [MEMORY_AND_WORKFLOW_INTELLIGENCE_GUIDE.md](MEMORY_AND_WORKFLOW_INTELLIGENCE_GUIDE.md)

---

## Phase 12 — Complete UI Functionality & Desktop Experience *(Complete)*

- Audited and completed all 12 active monochrome workspaces (`Dashboard`, `Assistant`, `Desktop & Files`, `Browser`, `Scheduler`, `Integrations`, `Memory`, `Intelligence`, `Approvals`, `Tools`, `History`, `Settings`), replacing placeholder `'Future'` navigation entries with complete API-driven functionality
- Built shared UI infrastructure (`EmptyState`, `ErrorState`, `SearchBar`, `Pagination`, `MarkdownContent` without raw HTML injection), `Ctrl+K` Global Command Palette searching live backend entities, WebSocket-driven `Ctrl+Shift+N` Notification Center with optional native OS alerts, collapsible sidebar, breadcrumbs, and offline backend recovery banner
- Upgraded `Dashboard` (live overview metrics, quick actions, recent executions, subsystem health), `Assistant` (thread search, clear/delete, stop generation, regenerate, code copy, active provider status), `Automations` (Automation Runs panel & saved template launcher), `Tools` (category/risk/state filtering & pre-run approval notices), `Approvals` (expired/cancelled queues, expiry enforcement, destructive warnings, duplicate-submit protection), `Scheduler` (Disabled/Cancelled KPIs & `EditScheduleModal`), `Integrations` (interactive Gmail, Google Calendar, and GitHub consoles routing writes through `ApprovalDialog`), `History` (execution, task, and audit log viewer), and `Settings` (6 organized preference & vault sections)
- Added conversation cleanup/archiving (`POST /api/v1/conversations/{id}/clear`, `DELETE /api/v1/conversations/{id}`) and terminal execution deletion (`DELETE /api/v1/executions/{id}`) preserving immutable audit history, hardened Electron IPC (`assertTrustedIpcSender`, `ALLOWED_MENU_COMMANDS`, dev-origin navigation allowlisting), added Playwright Chromium desktop UI E2E coverage, and documented in [PHASE12_UI_FUNCTIONALITY_GUIDE.md](PHASE12_UI_FUNCTIONALITY_GUIDE.md)

---

## Phase 12.5 — Premium UI/UX Refinement, Motion Design & Quality *(Complete)*

- Implemented centralized motion tokens and compositor-only keyframes in `desktop/src/styles/variables.css` and `desktop/src/styles/motion.css`, `PageTransition` route wrapper, `@media (prefers-reduced-motion: reduce)` support, and minimal geometric stroke SVGs in `Icons.tsx`
- Converted collapsible Sidebar into a smooth `236px ↔ 60px` monochrome icon rail with tooltips and active bar indicators, refined the compact `56px` Header toolbar, unified `--content-max-width: 1440px` framing, and wired `useDialogA11y` focus trapping/restoration into all dialogs and overlays
- Replaced whole-page spinner swaps and card bloat with layout-matched `Skeleton` loaders, unified `.ui-stat-strip` summary bars, dense `.ui-table` tabular views across `Dashboard`, `Tools`, `Approvals`, `AutomationRunsPanel`, and `History`, smart non-intrusive scroll-lock + fixed-height thinking bar in `Assistant`, and automated Playwright visual/responsive/accessibility coverage (`1280×720` to `2560×1440`), documented in [PHASE12_5_UI_UX_REFINEMENT_GUIDE.md](PHASE12_5_UI_UX_REFINEMENT_GUIDE.md)

---

## Phase 13 — Production Readiness, Windows Packaging & Release Engineering *(Complete)*

- Built standalone PyInstaller FastAPI backend bundle (`backend/run_server.py`, `backend/backend.spec` -> `backend/dist/pab-backend/pab-backend.exe`) with `_MEIPASS` resource/migration resolution and zero bundled secrets or test DBs
- Built Windows x64 NSIS desktop installer (`desktop/electron-builder.yml` -> `desktop/release/Personal-Automation-Bot-Setup.exe`) with Start Menu/Desktop shortcuts, monochrome multi-size `.ico`, isolated user-data persistence (`%APPDATA%\Personal Automation Bot\storage`), and `deleteAppDataOnUninstall: false`
- Hardened Electron main/preload/IPC security (`desktop/electron/main/window.ts`, `desktop/electron/ipc/security.ts`, `system-handlers.ts`, `desktop/index.html` CSP) and upgraded `BackendManager` with dynamic port-conflict allocation, backend restart IPC, crash detection, and clean process-tree teardown
- Migrated OAuth 2.0 CSRF/PKCE state tokens (`oauth_pending_states`) and integration write-idempotency guards (`integration_idempotency_keys`) to SQLite via Alembic migration `cf46c05aed63` so security state survives server restarts
- Implemented automatic pre-migration SQLite online backups, corruption quarantine recovery, manual backup/restore API endpoints (`/api/v1/system/backups*`), redacted diagnostics bundle export (`/api/v1/system/diagnostics*`), Settings diagnostics/backup UI, parameterized workflow template validation (`WorkflowRunRequest.parameter_overrides`), GitHub Actions CI release workflow (`.github/workflows/windows-release.yml`), and comprehensive Phase 13 unit, recovery, packaging, and native Electron E2E verification, documented in [PHASE13_PRODUCTION_READINESS_GUIDE.md](PHASE13_PRODUCTION_READINESS_GUIDE.md)

---

## Phase 14 — Release Candidate & Real-World Validation *(Complete — 0.14.0-rc.1)*

- Validated `0.13.0` baseline installer integrity, applied startup failure/migration error reporting and `BackendManager` connecting-state stability fixes, and tagged Release Candidate `0.14.0-rc.1` (`Personal-Automation-Bot-Setup.exe`, `143,883,553` bytes, SHA-256 `4C740C022FECBDF227732376F5ADCC863B893F1C30D14426CE9CA3A5292D1F25`)
- Executed Windows 11 silent NSIS installation, shortcut & Uninstall registry verification, installed backend data creation, clean uninstallation, and `%APPDATA%\Personal Automation Bot\storage` preservation (`scripts/validate-rc.ps1`)
- Verified repeated restart stability (`10` restarts, `0` orphans), backend crash detection + live Electron **Restart Backend** recovery, 30s sustained WebSocket/API soak, real Playwright Chromium automation + SSRF enforcement, full approval-gated filesystem organization, multi-revision schema upgrade (`e6d5701ecdb9 -> cf46c05aed63`), and Windows DPAPI encryption (`tests/e2e/test_phase14_rc_validation.py`)
- Published Release Candidate validation report & operational guides in [PHASE14_RELEASE_CANDIDATE_VALIDATION.md](PHASE14_RELEASE_CANDIDATE_VALIDATION.md) and [RELEASE_CANDIDATE_TEST_REPORT.md](RELEASE_CANDIDATE_TEST_REPORT.md)

---

## Phase 15 — Independent Security Audit, Hardening & Release Verification *(Complete — 0.14.0-rc.1)*

- Published formal Windows 11 desktop security threat model and audit reports ([THREAT_MODEL.md](THREAT_MODEL.md), [PHASE15_SECURITY_AUDIT_REPORT.md](PHASE15_SECURITY_AUDIT_REPORT.md), [SECURITY_TESTING_GUIDE.md](SECURITY_TESTING_GUIDE.md))
- Implemented targeted hardening fixes without rewriting existing subsystems: `LocalHostAndBodyLimitMiddleware` (`16 MiB` request body cap + loopback `Host` header validation), `/ws` CSWSH origin allowlist + `65,536`-char frame cap + `WebSocketManager` max connection bound (`32`), atomic crash-safe DPAPI vault `os.replace()` + `RLock`, formatted log argument + Bearer/API token prefix redaction, and exact packaged `file:///.../dist/index.html` + `URL.origin` validation in Electron
- Verified 0 production frontend vulnerabilities (`npm audit --omit=dev`), zero leaked `.env`/`.db`/`.vault` files in packaged artifacts, rebuilt `Personal-Automation-Bot-Setup.exe` (`143,890,597` bytes, SHA-256 `86E0E1D0B0D5DCA07BD6C74DBEAA0362301ABCEAB02A825F41FD26D4CEFCFEB7`), added 12 Phase 15 security regression tests (`test_phase15_security_audit.py`), and verified live packaged Electron E2E + short soak telemetry (`scripts/run-two-hour-soak.ps1`)
- Documented remaining environment-blocked GA release gates honestly: Clean Windows 11 VM validation ([CLEAN_WINDOWS11_VM_VERIFICATION.md](CLEAN_WINDOWS11_VM_VERIFICATION.md)), Live OAuth/Ollama tests ([LIVE_INTEGRATION_VERIFICATION.md](LIVE_INTEGRATION_VERIFICATION.md)), Full 2-Hour unattended soak ([TWO_HOUR_STABILITY_TEST_REPORT.md](TWO_HOUR_STABILITY_TEST_REPORT.md)), and Authenticode code signing ([AUTHENTICODE_SIGNING_READINESS.md](AUTHENTICODE_SIGNING_READINESS.md))

---

## Phase 15.1 — Security Remediation & Release Verification Closure *(Current — 0.14.0-rc.1)*

- Eliminated all critical (`1 -> 0`) and high (`13 -> 0`) desktop build advisories by upgrading `electron` (`34.5.8 -> 45.8.3`), `electron-builder` (`25.1.8 -> 26.18.1`), `esbuild` (`0.24.2 -> 0.25.12`), pinning `tar@^8.2.3` via npm `overrides`, updating CI Node.js to `22` (`.github/workflows/windows-release.yml`), adding `font-src 'self' data:` to CSP (`desktop/index.html`), and setting `signExecutable: false` (`desktop/electron-builder.yml`), documented in [DEPENDENCY_SECURITY_REMEDIATION.md](DEPENDENCY_SECURITY_REMEDIATION.md)
- Hardened the browser DNS-rebinding & `browser_allowed_local_hosts` security boundary (`browser_security.py`, `browser_context.py`, `browser_firewall.py`, `navigation.py`, `browser_factory.py`, `core/config.py`) with strict loopback-only resolution checks across all returned IPs, navigation-scoped host-to-IP pinning, cross-boundary `public -> private/local` and `local -> public -> local` redirect isolation, `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`, and 6 new tests in `test_phase15_1_browser_ssrf.py`, documented in [BROWSER_SSRF_REMEDIATION.md](BROWSER_SSRF_REMEDIATION.md)
- Enhanced `scripts/run-two-hour-soak.ps1` with CPU, WebSocket (`ws_ok`), process count, and SQLite size monitoring and verified a clean `123.5s` Electron `45.8.3` soak check; hoisted host-process parent lookups in `process_inspector.py`, `application_catalog.py`, and `window_inspector.py` (with regression test coverage in `tests/unit/test_windows_automation.py`); rebuilt `Personal-Automation-Bot-Setup.exe`; and tracked remaining external release gates in [PHASE15_1_SECURITY_REMEDIATION_REPORT.md](PHASE15_1_SECURITY_REMEDIATION_REPORT.md)

---

## Phase 15.2 — Multi-Provider AI Connectivity & Integration *(Current — 0.14.0-rc.1)*

- Integrated **Groq** (`groq`) and **OpenRouter** (`openrouter`) alongside **Ollama** (`ollama`) and **Google Gemini** (`gemini`) via a shared OpenAI-compatible client (`backend/app/ai/providers/openai_compat.py`) and the unified `AIProviderRegistry` / `AIProviderFactory` / `AIProviderManager` / `AIOrchestrator` architecture
- Added strict zero-cost model verification for OpenRouter (`openrouter/free` and `$0` `:free` models only; paid models blocked with `403 PAID_PROVIDER_BLOCKED`), Groq chat model filtering with live `/models` auto-selection defaulting to `openai/gpt-oss-20b`, `gsk_` / `sk-or-` DPAPI vault & log/diagnostic redaction, `POST /api/v1/ai/providers/{id}/disconnect`, `last_connected_at` / `last_error` / per-provider `timeout_seconds` tracking, opt-in approved cloud fallback (`cloud_fallback_enabled=false` default), 4-provider monochrome Settings cards (`AIProviderSettings.tsx`), manual Assistant provider selector, deterministic unit/API/E2E tests (`test_phase15_2_multi_provider_ai.py`, `test_phase15_2_ai_api.py`), and rebuilt `Personal-Automation-Bot-Setup.exe` (`184,117,583` bytes, SHA-256 `E136AAF28117ECC62A75662CA0BCD6D890861D797A2B80C34839A4FFECD74466`, `LeakedCount=0`), documented in [PHASE15_2_MULTI_PROVIDER_AI_REPORT.md](PHASE15_2_MULTI_PROVIDER_AI_REPORT.md)

---

## Future Maintenance & Signed Distribution

- **Code Signing**: Sign `Personal-Automation-Bot-Setup.exe` and `pab-backend.exe` with an organization Authenticode certificate via Windows CI secrets to eliminate Windows SmartScreen warnings on first run.
