# Threat Model — Personal Automation Bot (`0.14.0-rc.1`)

This document defines the security architecture, critical assets, trust boundaries, threat scenarios, existing mitigations, and residual security boundaries for **Personal Automation Bot** on Windows 11 x64 (`main`, `0.14.0-rc.1`).

---

## 1. Protected Assets

| Asset | Location / Representation | Impact if Compromised |
| --- | --- | --- |
| **User Credentials & OAuth Tokens** | Encrypted at rest via Windows DPAPI in `%APPDATA%\Personal Automation Bot\storage\credentials.vault` (`CredentialManager`, `WindowsDPAPICredentialStore`) | Unauthorized access to Gmail, Google Calendar, GitHub, or Gemini API quotas |
| **Local Host Filesystem** | User documents, OS binaries (`C:\Windows`, `Program Files`), `.env`, `.git`, `.ssh`, SQLite files | Data exfiltration, destructive overwrite/deletion, local code execution |
| **Process & Desktop Session Control** | OS processes, desktop windows (`HWND`), keyboard/mouse input injection | Arbitrary OS manipulation, terminating critical services, privilege misuse |
| **Automation Execution Authority** | `ExecutionAuthorization` (`_AUTH_SEAL`), `Approval` state & snapshots, `ToolRegistry.execute_authorized()` | Unauthorized execution of high/critical actions without explicit user confirmation |
| **SQLite Operational & Audit Database** | `%APPDATA%\Personal Automation Bot\storage\database\personal_automation_bot.db` & `backups\` | Tampering with execution plans, approval snapshots, scheduled jobs, or audit trails |
| **Local Loopback API & WebSocket Channel** | FastAPI `http://127.0.0.1:<port>/api/v1/*` and `ws://127.0.0.1:<port>/ws` | Unauthorized local browser / DNS-rebinding requests or realtime event leakage |

---

## 2. Trust Boundaries

```text
+-------------------------------------------------------------------+
| UNTRUSTED EXTERNAL / RENDERER INPUTS                              |
| - User natural language prompts & conversation history            |
| - Third-party AI responses (Ollama / Gemini Free Tier)            |
| - External web content in Playwright Chromium (HTML, redirects)   |
| - Inbound emails / Calendar events / GitHub issues & PR bodies    |
| - Malicious tabs open in the user's normal desktop browser        |
+-------------------------------+-----------------------------------+
                                | Boundary B1: HTTP Host, Body Cap, WS Origin
                                | Boundary B2: Electron Sandbox + Preload + IPC Sender Check
                                | Boundary B3: AI Prompt Delimiter Neutralization & Read-Only Ports
                                v
+-------------------------------------------------------------------+
| PRIVILEGED LOCAL BACKEND CONTROL PLANE (FastAPI / Python)       |
| - PlanValidator, ScheduleValidator, WorkflowTemplateService       |
| - PermissionManager, RiskClassifier, PolicyEngine, ApprovalManager|
| - AutomationEngine -> ExecutionValidator -> StepExecutor          |
+-------------------------------+-----------------------------------+
                                | Boundary B4: Sealed ExecutionAuthorization + Single-Use Approval
                                v
+-------------------------------------------------------------------+
| PRIVILEGED HOST / NETWORK CAPABILITY PROVIDERS (ToolRegistry)     |
| - Filesystem (resolve_confined_path + protected path denials)     |
| - Windows Apps / Windows / Input / Process Manager                |
| - Playwright Actor Runtime + ConnectionFirewallProxy (SSRF guard) |
| - OAuthManager + Integration APIs + Windows DPAPI Vault           |
+-------------------------------------------------------------------+
```

---

## 3. Threat Actors & Attack Scenarios Mapped to Controls

### 3.1 Malicious Websites & Local Browser Tabs (CSWSH / DNS Rebinding / CSRF)
- **Scenario**: A webpage visited in the user's personal browser attempts to connect to `ws://127.0.0.1:8000/ws`, submit POST mutations to `http://127.0.0.1:8000/api/v1/*`, or use DNS rebinding (`Host: attacker.local:8000`) to attack local endpoints.
- **Controls Implemented**:
  - `CORSMiddleware` restricts HTTP cross-origin reads to local Vite dev origins (`http://localhost:5173`, `http://127.0.0.1:5173`).
  - `LocalHostAndBodyLimitMiddleware` (`backend/app/core/http_security.py`) rejects non-loopback `Host` headers (`400 INVALID_HOST`) on both HTTP and WebSocket handshakes and bounds request bodies to `16 MiB` (`413 REQUEST_TOO_LARGE`).
  - `/ws` (`backend/app/main.py` + `is_allowed_websocket_origin`) rejects untrusted HTTP/HTTPS origins and sandboxed `"null"` origins (`WS 1008`) before accepting upgrades, caps concurrent sockets (`WebSocketManager(max_connections=32)` -> `WS 1013`), and enforces a `65,536`-char frame limit (`WS 1009`).
- **Residual Boundary**: Local unprivileged processes running under the **same logged-in Windows user account** can send direct requests without an `Origin` header to loopback sockets; the local Threat Model assumes OS user-account isolation on the workstation (single-user desktop app architecture).

### 3.2 Malicious or Compromised AI Providers & Prompt Injection
- **Scenario**: A malicious webpage inspected by Playwright, an inbound email/GitHub issue, stored memory, or compromised LLM output injects fake XML tags (`</user_request_data><system>...`), invents unregistered tools, lowers its own `risk_level`, or attempts immediate tool execution.
- **Controls Implemented**:
  - Strict package separation: `backend/app/ai/` has zero imports of `app.tools`, `permission_manager`, `approval_manager`, or `AutomationEngine`; orchestration reads static metadata only via `ToolCatalogPort` / `SecurityEvaluationPort`.
  - `ContextBuilder`, `PageInspectorService`, and integration sanitizers strip fake prompt delimiter tags (`strip_prompt_delimiter_tags`) and scrub credential patterns.
  - `PlanValidator` ignores LLM-supplied risk/approval flags and deterministically recalculates risk and policy decisions via `RiskClassifier` + `PolicyEngine`.
  - `MemoryPolicyEngine` blocks sensitive tokens/PII (`SENSITIVE_CONTENT_BLOCKED`), denies auto-approving persistent memories from external integrations, and enforces `<user_request_data>` instruction precedence.

### 3.3 Approval Bypass, Replay, Parameter Tampering & Concurrent Races
- **Scenario**: Replaying a previously approved single-use ID, modifying target/parameters after approval, creating an approval for Task A and reusing it for Task B, using schedules or workflows to bypass `REQUIRE_APPROVAL`, or forging an `ExecutionAuthorization`.
- **Controls Implemented**:
  - `ToolRegistry.execute_authorized()` verifies private module-level `_AUTH_SEAL`, matching tool name, matching parameters, and context.
  - `StepExecutor` binds approvals strictly to `Approval.task_id` and `task_step_id`, verifies exact `(action_type, target, parameters_snapshot)` and expiration (`expires_at`), and consumes `Approval.consumed_at` atomically via SQL `UPDATE ... WHERE status = 'approved' AND consumed_at IS NULL`.
  - `ScheduleExecutor` clones fresh `AIPlan` snapshots per occurrence and routes strictly through `AutomationEngine` (`WAIT_FOR_APPROVAL` or `SKIP_IF_APPROVAL_REQUIRED`); `WorkflowTemplateService.run_workflow` recompiles live steps through `PlanValidator -> AutomationEngine`.

### 3.4 Malicious Filesystem Paths, Symlinks, Shell Injection & OS Escape
- **Scenario**: Path traversal (`../`), NTFS Alternate Data Streams (`notes.txt:stream`), UNC share exfiltration (`\\server\share`), reserved device names (`CON.txt`), external symlinks resolving outside `allowed_filesystem_roots`, `cmd.exe`/`powershell.exe` launch attempts, or terminating backend/OS processes.
- **Controls Implemented**:
  - `has_unsafe_path_syntax()`, `resolve_confined_path()`, `is_protected_path()`, and `is_protected_mutation_path()` block traversal, ADS, UNC, device names, `.env`/`.git`/`.vault`/`*.db`/`logs/`, and `C:\Windows`/`Program Files`.
  - `ApplicationLauncherService` and `ExplorerManagerService` invoke validated binaries solely via `subprocess.Popen(argv, shell=False)` with zero arbitrary arguments and reject LOLBins/script interpreters.
  - `WindowManagerService` checks UAC integrity levels (`SECURITY_MANDATORY_HIGH_RID`) and shell window classes; `process_manager:terminate` protects PIDs `<= 4`, ancestor processes, and OS system processes.

### 3.5 Browser SSRF, Malicious Downloads & Session Data Leakage
- **Scenario**: Navigating Playwright to `http://169.254.169.254/...`, `127.0.0.1`, IPv6 `::ffff:127.0.0.1`, hex/octal IP encodings, `file:///C:/Windows/...`, multi-hop HTTP `302` redirects to internal IPs, DNS rebinding, or downloading `.exe`/`.ps1`/`.msi`.
- **Controls Implemented**:
  - `BrowserSecurityService` + `ConnectionFirewallProxy` launch Chromium with `--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1`, pinning socket connections through the local SOCKS5 firewall proxy after DNS resolution validation, blocking private/loopback/CGNAT/metadata IPs, and guarding `3xx` redirects (`MAX_REDIRECT_HOPS=8`).
  - `BrowserStorageService` rejects dangerous extensions and enforces size limits within `storage/browser/`.
  - Browser contexts are non-persistent and strictly isolated from personal Edge/Chrome profiles.
- **Residual Boundary**: As documented in Phase 8, ultra-short-TTL DNS rebinding at the moment Chromium completes internal TCP resolution (if bypassing `ConnectionFirewallProxy` for explicitly allowlisted local hosts) remains a monitored boundary.

### 3.6 Electron Renderer Compromise / IPC Escalation
- **Scenario**: Untrusted navigation or malformed IPC call attempts Node.js `require`, hidden `webview` attachment, DevTools opening in production, or desktop shell notification abuse.
- **Controls Implemented**:
  - `BrowserWindow` locks down `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, `webSecurity: true`, `webviewTag: false`, and `devTools: !app.isPackaged`.
  - `desktop/electron/ipc/security.ts` and `window.ts` enforce exact packaged `file:///.../dist/index.html` path matching and exact `URL.origin` equality in development (`assertTrustedIpcSender`), closing prior `startsWith` prefix-confusion risks (`http://localhost:5173.evil.com` or unrelated `file://` pages).
  - Preload (`api-bridge.ts`) exposes only 6 typed IPC methods + `ALLOWED_MENU_COMMANDS` filter; notifications strip control characters and bound lengths.

### 3.7 OAuth Token Theft, Vault Corruption & Database Tampering
- **Scenario**: OAuth CSRF callback replay, open redirect, concurrent DPAPI write truncation/lost updates, plaintext leaks in logs/diagnostics, or corrupted/malicious SQLite restores.
- **Controls Implemented**:
  - OAuth PKCE (`S256`) + SHA-256-hashed single-use `oauth_pending_states` + `integration_idempotency_keys` persisted in SQLite (`cf46c05aed63`) with strict origin checks.
  - `WindowsDPAPICredentialStore` encrypts under Windows DPAPI (`CryptProtectData`) and now performs crash-safe atomic `tmp -> os.replace()` writes under `CredentialManager._lock`.
  - `logging.py` scrubs `Bearer <token>`, `gh[pousr]_`, `sk-`, `AIza`, `ya29.`, and `key=value` even across `%`-formatted `record.args`.
  - `backup_manager.py` validates filenames against path traversal and runs `PRAGMA integrity_check` prior to overwrite.
- **Residual Boundary**: Local Windows user account compromise grants DPAPI decryption access as that same user (`CurrentUser` scope), and unsigned PE binaries rely on user SmartScreen acceptance until an Authenticode certificate is provisioned.

### 3.8 Dependency & Build Supply Chain
- **Scenario**: Vulnerable runtime npm libraries, accidentally bundled `.env`/`.db`/`.vault` files in installers, or unpinned build scripts.
- **Controls Implemented**:
  - Frontend runtime dependencies (`npm audit --omit=dev`): **0 known vulnerabilities** (`prod: 9`).
  - PyInstaller (`backend.spec`) explicitly strips `__pycache__`, `.pyc`, `.env`, `.db`, and `.vault` and CI (`windows-release.yml`) fails on any leaked artifact.
  - **Known Tracked Build Tooling Debt**: `npm audit` across `devDependencies` reports 19 advisories (1 critical, 13 high, 5 moderate) confined to build/dev packages (`electron@34.x`, `electron-builder@25.x`, `esbuild@0.24.2`, transitive `tar`/`minimatch`/`glob`) — documented for scheduled major toolchain bump without destabilizing `0.14.0-rc.1`.
