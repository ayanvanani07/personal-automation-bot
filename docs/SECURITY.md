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
