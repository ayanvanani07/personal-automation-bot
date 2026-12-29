# Security Architecture (Phase 2 Baseline)

## 1. Implemented Security Controls

1. **No Plaintext Credentials in Settings or Git**:
   - `AppSetting` validation (`app/schemas/settings.py`) blocks keys containing secret markers (`secret`, `password`, `passwd`, `token`, `api_key`, `apikey`, `private_key`, `credential`, `auth_key`).
   - `.env`, `*.pem`, `*.key`, `credentials.json`, `token.json`, local databases, and logs are excluded in `.gitignore`.
2. **Secret-Safe Logging**:
   - `RequestCorrelationFilter` (`app/core/logging.py`) attaches `request_id` for diagnostics and masks credential-like `key=value` substrings (`redact_sensitive_text`) before writing console or rotating log files.
3. **Validated Input & Mass-Assignment Prevention**:
   - All API endpoints bind separate Pydantic v2 `Create`, `Update`, and `Response` models (`extra` ignored by default, strict type/range/length validators, no raw ORM model binding).
4. **Sanitized Error Responses**:
   - Global handlers in `app/core/exceptions.py` catch `IntegrityError`, `SQLAlchemyError`, and unexpected exceptions, returning standardized `ErrorResponse` JSON payloads without exposing internal SQL queries, paths, or stack traces.
5. **Parameterized Queries & Data Integrity**:
   - All persistence operations use SQLAlchemy 2.x parameterized queries (`select()`, `where()`, ORM sessions).
   - SQLite enforces `PRAGMA foreign_keys=ON`. Task audit records (`task_steps`, `approvals`, `execution_logs`) use `ondelete="RESTRICT"` to prevent silent cascade deletion of audit history.
6. **CORS & Electron Process Isolation**:
   - FastAPI CORS restricts origins to configured `CORS_ORIGINS` and local desktop schemes.
   - Electron renderer runs with `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, `webSecurity: true`, and an allowlisted `contextBridge` API (`ipc-channels.ts`).

---

## 2. Planned Security Extensions (Phase 3+)

- Encrypted / Windows Credential Manager secret storage (`app/security/credential_manager.py`).
- Centralized policy engine, risk classification, permission enforcement, and interactive approval execution (`app/security/`).
