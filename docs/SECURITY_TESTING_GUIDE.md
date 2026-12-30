# Security Testing Guide — Personal Automation Bot

This guide documents how to run all automated security regression suites, static linters, packaging leak checks, and manual adversarial verification checks on Windows 11.

---

## 1. Automated Backend Security Suites

Activate or invoke the backend virtual environment cleanly from `backend\`:

```powershell
# Phase 15 Independent Security Audit & Hardening Suite (12 tests)
Push-Location backend
.\.venv\Scripts\python.exe -m pytest tests/unit/test_phase15_security_audit.py -v
Pop-Location
```

Full security test coverage across phases:

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest `
  tests/unit/test_security.py `
  tests/unit/test_browser_security_and_lifecycle.py `
  tests/unit/test_integrations_engine.py `
  tests/unit/test_memory_system.py `
  tests/unit/test_workflow_intelligence.py `
  tests/unit/test_scheduling_engine.py `
  tests/unit/test_phase13_production_readiness.py `
  tests/unit/test_phase15_security_audit.py -v
Pop-Location
```

Key behaviors asserted by `test_phase15_security_audit.py`:
- **DNS Rebinding & Payload Caps**: Rogue `Host` headers return `400 INVALID_HOST`; declared or chunked payloads > `16 MiB` return `413 REQUEST_TOO_LARGE`.
- **CSWSH & WebSocket Hardening**: Untrusted web origins (`https://evil.example.com`), sandboxed `"null"` origins, and origin-prefix spoofs (`http://localhost:5173.evil.com`) fail handshake with `WS 1008`; frames > `65,536` chars close with `WS 1009`; `WebSocketManager` rejects sockets past `max_connections` (`WS 1013`).
- **Log Redaction**: `%`-formatted log calls and `Bearer `, `ghp_`, `sk-`, `AIza`, `ya29.`, and `key=value` tokens are scrubbed before reaching stream or file handlers.
- **DPAPI Vault Atomicity & Concurrency**: Concurrent `CredentialManager` writes via Windows DPAPI preserve all keys cleanly with zero leftover `.tmp` files and opaque ciphertext on disk.
- **Approval Binding & Anti-Bypass**: Modified parameters, replayed approvals, expired approvals, forged `ExecutionAuthorization` seals, and high-risk schedules/workflows all fail closed cleanly.
- **Filesystem, Symlink & Browser SSRF**: Path traversal, NTFS ADS, UNC paths, simulated external symlink resolution, `.exe`/`.ps1` browser downloads, DNS-rebinding private IPs, and prompt delimiter injections are rejected cleanly.
- **Electron Hardening Regression**: Static assertions against `window.ts`, `ipc/security.ts`, and `index.html` verifying sandbox flags, strict CSP, exact packaged `file://.../dist/index.html` path checks, and `URL.origin` equality.

---

## 2. Static & Supply-Chain Checks

```powershell
# Backend Python lint checks
Push-Location backend; .\.venv\Scripts\python.exe -m ruff check app tests; Pop-Location

# Desktop TypeScript, ESLint, and Vite/Electron build
Push-Location desktop; npm run typecheck; npm run lint; npm run build; Pop-Location

# Production frontend runtime dependency vulnerability check
npm --prefix desktop audit --omit=dev

# Full dev+build dependency audit (track build tooling separately from shipped frontend runtime)
npm --prefix desktop audit
```

---

## 3. Packaging Secret-Leakage & Binary Verification

Verify `backend\dist\pab-backend` and `desktop\release\win-unpacked` never contain `.env`, `.db`, or `.vault` files:

```powershell
Get-ChildItem backend\dist\pab-backend, desktop\release\win-unpacked -Recurse -Include ".env", "*.db", "*.vault" -ErrorAction SilentlyContinue
```

Expected output: **zero matches**.

---

## 4. Native Electron E2E Security Verification

Verify live Electron renderer sandbox enforcement (`typeof window.require === 'undefined'`, `typeof window.process === 'undefined'`), dynamic port fallback, isolated `%APPDATA%` storage, and zero orphan `pab-backend.exe` processes on shutdown:

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest tests/e2e/test_native_electron_app.py -v
Pop-Location
```

---

## 5. Manual Adversarial Verification Probes (Optional)

With the packaged backend running on `http://127.0.0.1:<port>`:

1. **Test Host Rebinding Reject**:
   ```powershell
   Invoke-WebRequest -Uri "http://127.0.0.1:<port>/api/v1/health" -Headers @{ Host = "evil.attacker.com:8000" } -SkipHttpErrorCheck
   # Expected: StatusCode 400, code INVALID_HOST
   ```
2. **Verify OpenAPI / Docs Disabled in Frozen Production Build**:
   ```powershell
   Invoke-WebRequest -Uri "http://127.0.0.1:<port>/docs" -SkipHttpErrorCheck
   # Expected: StatusCode 404
   ```
3. **Inspect Diagnostics Bundle for Zero Secret Exposure**:
   Download `/api/v1/system/diagnostics/export` and confirm user home directories are replaced with `~` and no keys/tokens appear.
