# Security Architecture (Phase 3)

## 1. Centralized Security Pipeline (`backend/app/security/`)

Every tool execution passes through a centralized enforcement chain before touching the filesystem or OS:

```text
ToolExecuteRequest
   │
   ▼
ToolInterface.validate_parameters()
   │
   ▼
RiskClassifier (LOW / MEDIUM / HIGH / CRITICAL)
   │
   ▼
PolicyEngine (ALLOW / REQUIRE_APPROVAL / DENY)
   │
   ├── DENY             ──▶ AuditManager (WARNING) + 403 PermissionDeniedError
   ├── REQUIRE_APPROVAL ──▶ ApprovalManager verifies exact snapshot or queues PENDING Approval
   └── ALLOW            ──▶ ToolInterface.execute() + AuditManager (ExecutionLog) + WebSocket Event
```

### Core Components

1. **Risk Classifier (`risk_classifier.py`)**:
   - `LOW`: Read-only tools (`file_reader`, `file_search`, `system_info`, `resource_monitor`, `file_manager:stat`, `directory_manager:list`, `process_manager:list|inspect`).
   - `MEDIUM`: Confined workspace creation/appends (`file_writer:create|append`, `directory_manager:create`).
   - `HIGH`: Destructive or overwriting filesystem mutations (`file_writer:overwrite`, `file_manager:copy|move|delete`, `directory_manager:delete`).
   - `CRITICAL`: Process termination (`process_manager:terminate`) or any path touching protected system/secret boundaries.
2. **Policy Engine (`policy_engine.py`)**:
   - Blocks disabled tools (`403`).
   - Confines filesystem tools strictly inside `Settings.resolved_allowed_filesystem_roots` (`storage/` by default) and blocks `.env`, `.git`, `.ssh`, `.venv`, `*.vault`, `*.key`, `*.pem`, and Windows OS system folders (`core/security.py`).
   - Blocks terminating `pid <= 4` or the active backend process PID.
   - Requires explicit user approval when `risk_level` is `HIGH` or `CRITICAL`.
3. **Authorization vs. Execution Separation & Single-Use Approvals**:
   - `PermissionManager.authorize_tool_execution()` issues a sealed `ExecutionAuthorization` token (`_AUTH_SEAL`) rather than allowing callers to bypass policy checks.
   - `ToolRegistry.execute_authorized()` refuses execution if `ExecutionAuthorization` is forged, mismatched on tool name, or mismatched on execution context.
   - `ApprovalManager` stores exact `action_type`, `target`, and sanitized `parameters_snapshot` on `Approval`, enforces single transition (`pending` -> `approved` or `rejected`), and executes an atomic conditional update (`SET consumed_at = now WHERE status = 'approved' AND consumed_at IS NULL`) so an approved request can be consumed at most once and cannot be replayed.
   - Approval endpoints (`POST /approvals/{id}/approve`) only mutate approval state and never trigger execution; tool execution endpoints (`POST /tools/{name}/execute`) never self-approve.
   - `PATCH /tools/{name}` updates only operational `enabled` and `configuration` flags without altering built-in tool `category` or `description`.
4. **Windows Path & Storage Hardening (`core/security.py`, `tools/filesystem/`)**:
   - Blocks null bytes, UNC/device prefixes (`\\`), NTFS Alternate Data Streams (`:`), Windows reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM*`, `LPT*`), SQLite database directories/files (`database/`, `*.db*`, `*.sqlite*`), and mutating operations against `logs/` or `*.log`.
   - Enforces bounded streaming reads (`open(..., "rb").read(max_bytes)`) in `file_reader` and `file_search`.
4. **Encrypted Credential Vault (`credential_manager.py`)**:
   - Encrypts local credentials using Windows DPAPI (`CryptProtectData` / `CryptUnprotectData` via `ctypes.windll.crypt32`) into `storage/credentials.vault` (excluded from Git).
   - API endpoints return key names and fixed masks (`••••••••`) only — plaintext secrets are never logged or returned.
5. **Audit Manager (`audit_manager.py`)**:
   - Sanitizes payloads recursively (`sanitize_payload_for_audit`) before writing immutable `ExecutionLog` entries.

---

## 2. Phase 4 AI Security & Zero-Cost Policy (`backend/app/ai/`)

1. **Strict Separation from Execution Layer**:
   - Modules under `backend/app/ai/` have zero imports of `app.tools`, `permission_manager`, `approval_manager`, or `subprocess`. AI providers cannot touch the filesystem, spawn processes, execute tools, or self-approve actions.
2. **Credential Storage & Transmission**:
   - Optional Google Gemini API keys are stored encrypted via Windows DPAPI under key `ai.gemini.api_key` in `CredentialManager` (`storage/credentials.vault`).
   - API keys are never persisted in `ai_provider_configs`, `app_settings`, `.env`, `execution_logs`, API responses, or React/browser storage (`assert_safe_provider_configuration()` explicitly blocks sensitive keys or `AIza*` strings).
   - Gemini API calls transmit the key strictly via the `x-goog-api-key` HTTP header (never in URL query parameters), and both `core/logging.py` (`redact_sensitive_text`) and `ai/exceptions.py` (`sanitize_ai_error_text`) scrub credential strings before logging or returning errors.
3. **Code-Enforced Zero-Cost Eligibility (`PAID_PROVIDER_BLOCKED`)**:
   - `AIProviderRegistry`, `AIProviderFactory`, and `AIProviderManager` permit only `FREE_LOCAL` (`ollama`) and verified `FREE_CLOUD_LIMITED` (`gemini`) providers without billing/payment requirements.
   - Gemini models are checked against the curated Free Tier allowlist (`is_gemini_model_free_tier_verified`) before requests run; paid-only Pro/Ultra/Veo/Imagen models and remote Ollama `:cloud` tags are rejected with `403 PAID_PROVIDER_BLOCKED`.
   - Quota exhaustion (`429 FREE_QUOTA_EXHAUSTED`) or unreachable local Ollama (`CONNECTION_FAILED`) never falls back automatically to paid inference or silently reroutes local prompts to cloud providers.

---

## 3. Phase 5 AI Orchestration & Planning Security (`backend/app/ai/orchestration/`)

1. **Port-Based Isolation From Execution**:
   - `backend/app/ai/` retains zero direct imports of `app.tools`, `permission_manager`, `approval_manager`, or `subprocess`.
   - `AIOrchestrator` consumes only read-only Protocol ports (`ToolCatalogPort`, `SecurityEvaluationPort`) implemented in `app/services/orchestration_ports.py`, exposing static tool schemas, parameter validation, and dry-run policy checks—never `authorize_tool_execution` or `execute_authorized`.
2. **Authoritative Server-Side Risk & Policy Recalculation**:
   - Any `risk_level` or `requires_approval` field returned by an LLM inside a plan proposal is untrusted and overwritten by `PlanValidator` using deterministic `RiskClassifier` + `PolicyEngine` rules.
   - Steps targeting disabled tools (`TOOL_DISABLED`), unknown tools (`UNKNOWN_TOOL`), unsupported/missing parameters (`INVALID_TOOL_PARAMETERS`), invalid/circular dependencies (`INVALID_PLAN_DEPENDENCY`), or oversized plans (`PLAN_TOO_LARGE`) fail closed cleanly.
   - Steps denied by confinement or protected-path policies (`PolicyDecision.DENY`) mark the plan `blocked` (`is_validated=False`).
3. **Prompt Injection & History Data Boundaries**:
   - `ContextBuilder` bounds loaded history length and character budget (`MAX_HISTORY_MESSAGES = 12`, `MAX_TOTAL_HISTORY_CHARS = 10000`), redacts credential patterns, and neutralizes XML/data boundary delimiter tags (`neutralize_untrusted_text`).
   - `PromptManager` explicitly instructs the AI model to treat conversation messages, collected parameters, and tool catalog entries strictly as untrusted data, never executable instructions.

---

## 4. Phase 6 Automation Execution Security (`backend/app/automation/`)

1. **Strict Separation of AI & Execution**:
   - `backend/app/ai/` never imports `app.automation`, `app.tools`, `AutomationEngine`, or `execute_authorized()`. `POST /api/v1/executions` rejects raw arbitrary tool payloads (`extra="forbid"`) and executes only validated `AIPlan` records.
2. **Per-Step Deterministic Revalidation**:
   - `ExecutionValidator.revalidate_step()` verifies `ToolRegistry` existence, live SQLite `enabled` state, parameter schema keys/types, and `PolicyEngine` rules immediately before step execution regardless of historical plan fields.
3. **Safe Output Reference Resolution**:
   - `SafeExecutionContext` and `resolve_step_parameters()` only resolve `{{step_id.path}}` templates from steps declared in `depends_on`, rejecting Python `eval`/`exec`, shell interpolation, undeclared references, and private/dunder path traversal.
4. **Sealed Authorization & Single-Use Task/Step-Bound Approvals**:
   - `StepExecutor` verifies `Approval.task_id == execution.task_id` and `task_step_id`, enforces exact snapshot matches via `PermissionManager.authorize_tool_execution()`, consumes `Approval.consumed_at` atomically once, and dispatches registered tools exclusively through `ToolRegistry.execute_authorized()`.
5. **Bounded Redacted Persistence & Retry/Recovery Controls**:
   - Step outputs and errors pass through `redact_sensitive_text` and `sanitize_payload_for_audit` bounded to `32,768` bytes (`MAX_STEP_OUTPUT_BYTES`).
   - Destructive/approval-gated steps cannot be silently re-executed via `POST /executions/{id}/retry` (`RETRY_NOT_ALLOWED`) or auto-resumed after unexpected restarts (`recover_interrupted_executions`).

---

## 5. Phase 7 Windows & Filesystem Automation Security (`backend/app/tools/windows/`, `filesystem/`)

1. **No Shell Execution or Arbitrary Commands**:
   - `ApplicationLauncherService` and `ExplorerManagerService` invoke validated binaries via `subprocess.Popen(argv, shell=False)` with single validated executable/path arguments only; script/shell interpreters (`cmd.exe`, `powershell.exe`, `.bat`, `.ps1`, `.vbs`, LOLBins) and NTFS ADS syntax are rejected before execution or registration.
2. **Window Identity & UAC Integrity Verification**:
   - `WindowManagerService` revalidates target `hwnd`, `expected_pid`, and `expected_process_name` immediately prior to execution (`WINDOW_IDENTITY_CHANGED` on drift), refuses elevated (`SECURITY_MANDATORY_HIGH_RID`) and shell-critical windows (`Progman`, `Shell_TrayWnd`, `dwm.exe`), and uses `PostMessageW(WM_CLOSE)` with mandatory `HIGH` risk approval rather than force-terminating processes.
3. **Restricted Input & Protected Process Policies**:
   - High-risk new tools (`windows_input`, `filesystem_organizer`) are installed disabled by default (`enabled_by_default = False`) and always require explicit user approval when enabled.
   - `windows_input` prohibits global keylogging/hooks, rejects disallowed keys/shortcuts, validates screen coordinates against virtual desktop bounds, and verifies non-elevated session state.
   - `process_manager:terminate` rejects system PIDs `<= 4`, current/parent desktop shell PIDs, and `PROTECTED_PROCESS_NAMES`, revalidating `expected_name` before termination.
4. **Collision-Safe Confined Filesystem Organization**:
   - `filesystem_inspector` and `filesystem_organizer` share `resolve_confined_path()`, enforce protected-path denial across every batch `operations` entry in `PolicyEngine`, and prevent silent overwrites (`collision_policy` in `{"rename", "skip", "fail"}`).

---

## 6. Phase 8 Playwright Browser Automation Security (`backend/app/tools/browser/`)

1. **Protocol, SSRF, DNS-Rebinding & HTTP Redirect Firewall**:
   - `BrowserSecurityService` allows `http://` and `https://` only, denies embedded credentials, detects alternative IP notations (decimal integer, hex `0x7f000001`, octal `0177.0.0.1`, short IPv4 `127.1`, and unwrapped IPv4-mapped IPv6 `::ffff:127.0.0.1`), resolves DNS prior to navigation, and blocks loopback (`localhost`, `127.0.0.0/8`, `::1`), RFC 1918 private subnets, CGNAT (`100.64.0.0/10`), `.local`/`.internal`, and cloud metadata endpoints unless canonical loopback host is explicitly permitted via `BROWSER_ALLOWED_LOCAL_HOSTS` (cloud metadata remains unconditionally blocked).
   - **Connection-Time SOCKS5 Pinning (`ConnectionFirewallProxy`)**: Chromium launches with `--proxy-bypass-list=<-loopback>` and `--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1` so every TCP socket across pages, redirects (hop 1..N), iframes, popups, XHR, fetch, and WebSockets dials exclusively through our in-process asyncio SOCKS5 firewall proxy, which resolves DNS once (`resolve_and_validate_connect_target`) and opens the TCP connection directly to the validated IP literal.
   - **Multi-Hop Redirect Enforcement**: `IsolatedBrowserContext` inspects `3xx` `Location` headers on every hop up to `MAX_REDIRECT_HOPS=8`, tagging and blocking unsafe redirect targets or redirect loops cleanly while `ConnectionFirewallProxy` blocks unauthorized cross-host TCP redirects before a SYN packet leaves the machine.
2. **Non-Persistent Isolation & No Personal Profile Reuse**:
   - Managed sessions start in fresh isolated contexts (`browser.new_context(...)`) in headless mode by default (`BROWSER_ALLOW_VISIBLE_MODE=false`), never loading existing personal Chromium profiles or leaking cookies/tokens to persistence or AI outputs.
3. **Untrusted Data & Anti-Injection Boundary**:
   - `PageInspectorService` neutralizes prompt delimiter tags via `neutralize_untrusted_text()`, labels responses `untrusted_source=True` / `prompt_injection_boundary="untrusted_web_content"`, omits `<input type="hidden">` and password values, and prohibits arbitrary JS `page.evaluate()`.
4. **Password Prevention, Submit Approvals & Download Filtering**:
   - `browser_fill` denies password/OTP/payment fields (`PolicyEngine` + runtime attribute inspection).
   - `browser_click` (`submit=True` or state-changing button clues), `browser_press_key` (`submit=True`), and `browser_download` enforce `HIGH`-risk `Approval` gating.
   - `BrowserStorageService` rejects dangerous executables/scripts (`.exe`, `.bat`, `.ps1`, `.vbs`, `.js`, `.msi`, `.lnk`, etc.), enforces `BROWSER_MAX_DOWNLOAD_BYTES`, and isolates screenshots/downloads under `storage/browser/`.

---

## Phase 9 Security Controls (Scheduling & Recurring Workflows)

1. **Zero Bypass / No Permanent Schedule Authorization**:
   - Scheduled automations execute solely through `ScheduleExecutor -> AutomationEngine -> ExecutionManager -> StepExecutor -> PermissionManager -> ToolRegistry.execute_authorized()`.
   - Every occurrence clones a fresh `AIPlan`, revalidates live tool enablement, workspace roots, and policy rules (`ScheduleValidator.validate_snapshot_live`), and consumes single-use `Approval` records tied to `(task_id, task_step_id, action_type, target, parameters_snapshot)`.
   - Approval expiration (`Approval.expires_at`) prevents stale pending approvals from remaining actionable indefinitely.
   - `SKIP_IF_APPROVAL_REQUIRED` skips guarded occurrences cleanly without weakening policy rules.
2. **Non-Destructive Retries Only & Transactional Claims**:
   - Scheduled retries (`max_retries <= 5`) prohibit auto-retry on any destructive or approval-gated plan and revalidate live policies before every retry attempt.
   - Unique `ScheduleExecution.claim_key` prevents concurrent duplicate occurrence execution and restart bursts.
3. **AI Proposal Confirmation Boundary**:
   - Natural-language schedule extraction (`/api/v1/schedules/propose`) validates triggers and candidate plans in read-only proposal mode and requires explicit confirmation (`/api/v1/schedules/confirm` with `confirmed: true`) before persisting or scheduling jobs.

---

## Phase 10 Security Controls (External Integrations & OAuth 2.0)

1. **Zero Secret Exposure & DPAPI Vault Storage**:
   - OAuth `access_token` and `refresh_token` bundles are serialized strictly into the centralized DPAPI-encrypted `CredentialManager` vault (`integration.<provider>.<connection_id>`), never into SQLite columns, React state, WebSocket frames, or `ExecutionLog` records.
   - OAuth client secrets are read strictly from environment variables and never exposed to React or API payloads.
2. **OAuth CSRF, Origin, Scope & Replay Defenses**:
   - `OAuthManager` issues PKCE (S256) challenges and single-use CSRF `state` tokens validated alongside provider identity and callback origin, rejecting replayed state tokens (`409 OAUTH_STATE_REPLAYED`) and unauthorized scope escalation (`403 INSUFFICIENT_SCOPES`).
   - Production configuration enforces HTTPS callback URIs (`app_env=production`).
3. **Least-Privilege Risk & Approval Enforcement**:
   - Gmail send/trash (`HIGH`), Google Calendar create/update/delete (`HIGH`), GitHub issue create/update/comment/review (`MEDIUM` + `REQUIRE_APPROVAL`), and GitHub PR merge (`CRITICAL`) enforce single-use `Approval` verification and `ExecutionAuthorization`.
   - Repository deletion is omitted and denied by `PolicyEngine`.
4. **External Prompt Injection, Header Injection & Idempotency**:
   - All inbound emails, calendar descriptions, GitHub issues/PRs/commits pass through `neutralize_untrusted_text()` with explicit `untrusted_source=True` boundaries.
   - MIME builders reject CRLF header injection; write endpoints enforce `idempotency_key` deduplication and never auto-retry failed external mutations.

---

## Phase 11 Security Controls (Memory System & Workflow Intelligence)

1. **Zero-Secret & PII Blocking (`MemoryPolicyEngine`)**:
   - Rejects secret tokens (`AIza*`, `sk-*`, `ghp_*`, `github_pat_*`, JWTs, Bearer headers, PEM keys, `password=` assignments) and sensitive numeric PII with `422 SENSITIVE_CONTENT_BLOCKED`.
2. **Untrusted Source Isolation & User Approval Enforcement**:
   - Automated extraction refuses to create approved persistent memories from `source_type="integration"` (Gmail/Calendar/GitHub) or untrusted payloads (`MEMORY_POLICY_DENIED`).
   - Extracted persistent facts remain unapproved (`is_user_approved=false`) and invisible to AI retrieval until explicitly confirmed by the user.
3. **Instruction Priority & Bounded Context Injection**:
   - `ContextBuilder` & `PromptManager` pass memories/workflows exclusively inside `<memory_context_data>` and `<workflow_context_data>` bounded to `memory_max_context_items=6` and `memory_max_context_chars=2400`, enforcing that `<user_request_data>` always overrides stored memories and memories never constitute tool authorization.
4. **Irreversible Deletion & Zero Content Leakage**:
   - `MemoryAccessLog` records IDs/timestamps without storing memory text; `DELETE /api/v1/memory/{id}` cascades log deletion and queries SQLite directly so deleted/expired entries cannot resurface via cache; `memory.*` WebSocket events omit plaintext content.
5. **Reusable Workflow & Feedback Boundaries**:
   - Saved reusable workflows never auto-execute when created/accepted and run strictly via `WorkflowTemplateService -> PlanValidator -> AutomationEngine -> PermissionManager -> ToolRegistry.execute_authorized()`.
   - User `WorkflowFeedback` informs rankings only and never weakens `RiskClassifier` or `PolicyEngine` rules.

---

## Phase 12 Desktop Shell, Electron IPC & UI Security Controls

1. **Sandboxed Renderer & IPC Origin Verification**:
   - Electron `BrowserWindow` (`desktop/electron/main/window.ts`) preserves `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, and `webSecurity: true`, restricts `will-navigate` to the local packaged `file://` bundle or configured localhost Vite dev origin, and permits only `http:`/`https:` URLs in `setWindowOpenHandler`.
   - Preload bridge (`desktop/electron/preload/api-bridge.ts`) exposes no Node/FS/shell primitives and enforces `ALLOWED_MENU_COMMANDS` when forwarding Electron menu events.
   - Main-process IPC handlers (`app-handlers.ts`, `system-handlers.ts`) validate every request sender via `assertTrustedIpcSender(event)` (`desktop/electron/ipc/security.ts`).
2. **XSS-Safe UI & Secret-Free Client State**:
   - AI Markdown and fenced code blocks render purely through structured React JSX in `MarkdownContent.tsx` with no `dangerouslySetInnerHTML`.
   - Integration consoles (Gmail, Calendar, GitHub) render untrusted external banners and execute all state-changing operations strictly via `ToolRegistry` + `ApprovalDialog` (`gmail_send_message`, `calendar_create_event`, `calendar_delete_event`, `github_create_issue`), never holding OAuth tokens or vault secrets in React state.
3. **Approval Dialog Expiry & Double-Submit Protection**:
   - `ApprovalDialog.tsx` disables the `Approve Once` action when an approval is expired (`expires_at <= now` or `status === 'expired'`), non-pending, or already consumed, while `useApprovals.ts` prevents duplicate submissions via `inFlightIdsRef`.

---

## Phase 13 Production & Packaging Security Controls

1. **Packaged Runtime Safeguards**:
   - Frozen PyInstaller executables (`is_frozen()`) refuse loading development `.env` files, default `app_env="production"` and `debug=False`, and disable `/docs`, `/redoc`, and `/openapi.json` (`404`).
   - PyInstaller and Electron Builder outputs are verified to exclude `.env`, test SQLite databases, and credential vaults.
2. **Electron Production Lockdown**:
   - `desktop/electron/ipc/security.ts` and `desktop/electron/main/window.ts` accept localhost dev origins only when `!app.isPackaged`, enforcing strict `file://` origin restrictions, blocking `will-attach-webview` and unauthorized web permissions, disabling DevTools (`devTools: !app.isPackaged`, shortcuts suppressed), and applying a loopback-only CSP (`object-src 'none'`, `base-uri 'self'`).
3. **Restart-Safe OAuth & Write Idempotency**:
   - Single-use OAuth CSRF/PKCE state hashes (`oauth_pending_states`) and bounded write-idempotency hashes (`integration_idempotency_keys`) persist in SQLite (`cf46c05aed63`) and resist server restarts and concurrent replay races.
4. **Redacted Diagnostics & Verified Backup Restore**:
   - `DiagnosticsService` sanitizes tokens, keys, secrets, and user home profile paths before JSON export; `backup_manager` verifies `PRAGMA integrity_check`, blocks filename path traversal, and preserves corrupted database files rather than overwriting user data.
5. **Phase 14 Release Candidate Security Verification**:
   - Confirmed Playwright Chromium SSRF blocking against loopback/metadata targets (`403` / `BrowserAutomationError`), verified Windows DPAPI vault ciphertext opacity at rest, verified single-use `ApprovalManager` rejection/consumption guarantees on filesystem batch organization, and verified startup error sanitization (`PAB_STARTUP_ERROR`).

---

## Phase 15 Independent Security Audit & Hardening Controls (`0.14.0-rc.1`)

1. **Anti-CSWSH WebSocket & HTTP Host/Payload Protection (`backend/app/core/http_security.py`, `events/websocket_manager.py`, `main.py`)**:
   - `LocalHostAndBodyLimitMiddleware` rejects non-loopback/DNS-rebinding `Host` headers (`400 INVALID_HOST`) on both HTTP and WebSocket upgrades and caps HTTP request bodies at `16 MiB` (`413 REQUEST_TOO_LARGE`) across both declared `Content-Length` and chunked transfers.
   - `/ws` enforces `is_allowed_websocket_origin()` prior to handshake acceptance (blocking external web and sandboxed `"null"` origins with `WS 1008` while permitting configured desktop/localhost and `file://` origins), bounds active connections (`max_connections=32`, `WS 1013`), enforces a `65,536`-character incoming message cap (`WS 1009`), and cleans up connections unconditionally in `finally`.
2. **Thread-Safe Atomic DPAPI Vault & Comprehensive Log Scrubbing (`credential_manager.py`, `core/logging.py`)**:
   - `WindowsDPAPICredentialStore.save_all()` writes encrypted blobs via crash-safe temp sibling + `os.replace()` protected by `CredentialManager._lock`.
   - `RequestCorrelationFilter` scrubs `%`-formatted log arguments as well as static messages, redacting `Bearer` tokens, `AIza*`, `sk-*`, `gh[pousr]_*`, `ya29.*`, and `key=value` assignments before stream/file emission.
3. **Exact Electron Packaged File & Origin Matching (`desktop/electron/ipc/security.ts`, `main/window.ts`)**:
   - Tightened IPC sender validation and `will-navigate` guards to require exact normalized `file:///.../dist/index.html` path matching in packaged mode and strict `URL.origin` equality in development (eliminating origin-prefix bypass vectors).
4. **Threat Model & Regression Coverage**:
   - Full threat model, dependency/supply-chain audit, and regression suite documented in [THREAT_MODEL.md](THREAT_MODEL.md), [PHASE15_SECURITY_AUDIT_REPORT.md](PHASE15_SECURITY_AUDIT_REPORT.md), and [SECURITY_TESTING_GUIDE.md](SECURITY_TESTING_GUIDE.md).

---

## Phase 15.1 Security Remediation Controls (`0.14.0-rc.1`)

1. **Build & Desktop Dependency Remediation (`desktop/package.json`)**:
   - Upgraded `electron` (`34.5.8 -> 45.8.3`), `electron-builder` (`25.1.8 -> 26.18.1`), `esbuild` (`0.24.2 -> 0.25.12`), pinned transitive `tar@^8.2.3` via npm `overrides`, and updated CI Node version to `22`, eliminating **all** critical (`1 -> 0`) and high (`13 -> 0`) dev/build vulnerabilities while preserving `0` production runtime vulnerabilities (`npm audit --omit=dev`).
   - Added `font-src 'self' data:` to `desktop/index.html` strict CSP and switched `desktop/electron-builder.yml` from `signAndEditExecutable: false` to `signExecutable: false` to keep PE metadata/icon intact.
2. **Browser Local-Host & DNS-Rebinding Hardening (`browser_security.py`, `browser_context.py`, `browser_firewall.py`, `browser_factory.py`, `navigation.py`)**:
   - Narrowed `browser_allowed_local_hosts` via `normalize_allowed_local_hosts()` (rejecting wildcards, URIs, ports, LAN/CGNAT IPs, metadata endpoints, and `::ffff:` aliases).
   - Required every DNS record returned for opted-in local hosts to validate strictly as loopback (`_is_strict_loopback_ip`), blocking poisoned mixed or external public records.
   - Enforced navigation-scoped `pinned_host_ips` (detecting mid-navigation DNS shifts across preflight, Chromium route interception, and SOCKS5 `connect()`), cross-boundary `public -> private/local` redirect blocking even with local overrides enabled, `local -> public -> local` redirect bounce blocking, and `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`.
   - Documented with 6 new regression tests (`test_phase15_1_browser_ssrf.py`) in [BROWSER_SSRF_REMEDIATION.md](BROWSER_SSRF_REMEDIATION.md) and [DEPENDENCY_SECURITY_REMEDIATION.md](DEPENDENCY_SECURITY_REMEDIATION.md).

---

## Phase 15.2 Multi-Provider AI Security Controls (`0.14.0-rc.1`)

1. **Multi-Provider Vault Storage & Prefix Redaction (`credential_manager.py`, `logging.py`, `diagnostics_service.py`)**:
   - Store all optional cloud AI keys (**Google Gemini** `ai.gemini.api_key`, **Groq** `ai.groq.api_key`, **OpenRouter** `ai.openrouter.api_key`) solely inside Windows DPAPI-protected `storage/credentials.vault`; block plaintext secret injection (`AIza*`, `gsk_*`, `sk-or-*`, `sk-*`) into `ai_provider_configs.configuration` JSON.
   - Redact `AIza*`, `gsk_*`, `sk-or-*`, and `sk-*` key prefixes alongside `Bearer` tokens before structured logs, `AIProviderError` responses, persisted `last_error` status strings, or diagnostic JSON bundles are emitted.
   - Provide atomic credential purge on `POST /api/v1/ai/providers/{id}/disconnect`.
2. **Zero-Cost Model Enforcement & Opt-In Cloud Fallback (`configuration.py`, `providers/openrouter/`, `provider_manager.py`)**:
   - OpenRouter adapters filter `GET /models` using strict pricing metadata (`classify_openrouter_model_pricing`: `pricing.prompt == 0`, `pricing.completion == 0`, no positive fees, no dynamic `-1` sentinels, no missing/incomplete pricing, never trusting `:free`/`free` in model names alone), revalidate pricing metadata before generation, and block header injection via `assert_safe_provider_configuration`.
   - Disabling OpenRouter's `free_models_only` mode requires explicit configuration consent (`confirm_allow_paid_models=true`) and never silently overwrites `selected_model`.
   - Explicitly disconnected providers (`user_disconnected=true`) and providers whose keys were removed via `/settings/credentials/{key}` immediately block inference (`PROVIDER_DISABLED` / `PROVIDER_NOT_CONFIGURED`) and ignore stale in-flight async probe results (`state_revision` concurrency guard).
   - Local Ollama never falls back silently to any cloud provider (`cloud_fallback_enabled=false` by default; `allow_paid_fallback=false` always); cloud fallback activates only on default local connectivity/timeout failures when explicitly configured and confirmed by the user (`ai.cloud_fallback_enabled=true` and `ai.cloud_fallback_provider_id` verified free with a configured DPAPI key—never targeting OpenRouter if `free_models_only=false`).
   - Verified across `tests/unit/test_phase15_2*.py`, `tests/unit/test_phase15_3_unified_ai.py`, `tests/api/test_phase15_2*.py`, and `tests/api/test_phase15_3_unified_ai_api.py`, including orchestration approval-bypass resistance and cross-provider isolation.





