# Troubleshooting Guide — Personal Automation Bot

## 1. Backend Shows "Disconnected" or "Backend Issue"

1. Click **Restart Backend** in the top alert banner inside the desktop app.
2. Open the local shell and backend logs inside `%APPDATA%\Personal Automation Bot\storage\logs\`:
   - `electron-shell.log` — Electron `BackendManager` startup & port selection messages
   - `app.log` — FastAPI, Alembic, SQLite, AI provider, and execution logs (secrets redacted)
3. Check whether antivirus software quarantined `resources\backend\pab-backend.exe` inside the installation directory; restore/whitelist if necessary.
4. Port `8000` conflict: By default, if another service occupies `127.0.0.1:8000`, Electron automatically allocates an available loopback port and routes both REST and WebSocket traffic cleanly. Check **Settings -> Application -> Refresh Diagnostics** to verify connectivity.

---

## 2. Database Integrity Warning or Recovery Event

- On every launch, the backend runs SQLite `PRAGMA integrity_check` before applying migrations.
- If corruption is detected (for example after sudden power loss):
  - The damaged database file (plus `-wal` and `-shm` sidecars) is preserved safely inside `%APPDATA%\Personal Automation Bot\storage\backups\corrupted-*.db` and never silently discarded.
  - If a healthy `pab-backup-*.db` exists, the backend restores it automatically; otherwise it initializes a clean schema.
- You can manually verify and restore any previous snapshot from **Settings -> Application -> SQLite Backups & Recovery**.

---

## 3. Ollama Connection Errors

- Verify Ollama is running locally (`ollama list` or `http://localhost:11434/api/tags`).
- Pull a lightweight model if none are installed (e.g., `ollama pull llama3.2:3b` or `ollama pull qwen2.5:3b`).
- Click **Test Connection** under **Settings -> AI Configuration**.

---

## 4. Playwright Browser Tool Errors

- Browser automation requires Playwright Chromium binaries installed on the host. If Chromium is missing on a fresh Windows machine, install it using Playwright or verify no corporate proxy blocks Chromium launch.

---

## 5. Security Request Rejection Codes (`INVALID_HOST` / `REQUEST_TOO_LARGE` / `WS 1008`)

- `HTTP 400 INVALID_HOST`: The backend accepts HTTP/WebSocket traffic strictly addressed to local loopback hosts (`127.0.0.1`, `localhost`, `[::1]`). Ensure no external host proxy header is rebinding requests.
- `HTTP 413 REQUEST_TOO_LARGE` / `WS 1009`: API payloads above `16 MiB` and single WebSocket frames above `65,536` characters are rejected to protect memory stability.
- `WS 1008`: WebSocket `/ws` rejects non-desktop web `Origin` headers (including `"null"` sandbox origins) to prevent Cross-Site WebSocket Hijacking.

---

## 6. Exporting Diagnostics & Running Stability Checks for Support

- Go to **Settings -> Application** and click **Export Diagnostics** (`pab-diagnostics-*.json`).
- Verify (optional) that the exported JSON contains database state, Alembic version, redacted log tail, and subsystem counts with zero plaintext tokens or passwords.
- To run an isolated runtime stability soak locally, execute `.\scripts\run-two-hour-soak.ps1 -DurationMinutes 120 -IntervalSeconds 60` (see [TWO_HOUR_STABILITY_TEST_REPORT.md](TWO_HOUR_STABILITY_TEST_REPORT.md)).
- For startup failure error strings (`PAB_STARTUP_ERROR`), failed migration recovery, and corrupted DB restoration steps, see [Production Recovery Guide](PRODUCTION_RECOVERY_GUIDE.md).
