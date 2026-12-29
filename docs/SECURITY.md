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
3. **Approval Manager (`approval_manager.py`)**:
   - Stores exact `action_type`, `target`, and sanitized `parameters_snapshot` on `Approval`.
   - Enforces single transition (`pending` -> `approved` or `rejected`) and blocks approval replay if `action_type`, `target`, or `parameters_snapshot` changes.
4. **Encrypted Credential Vault (`credential_manager.py`)**:
   - Encrypts local credentials using Windows DPAPI (`CryptProtectData` / `CryptUnprotectData` via `ctypes.windll.crypt32`) into `storage/credentials.vault` (excluded from Git).
   - API endpoints return key names and fixed masks (`••••••••`) only — plaintext secrets are never logged or returned.
5. **Audit Manager (`audit_manager.py`)**:
   - Sanitizes payloads recursively (`sanitize_payload_for_audit`) before writing immutable `ExecutionLog` entries.
