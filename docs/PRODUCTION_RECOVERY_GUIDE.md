# Production Error Handling & Recovery Guide

## 1. Backend Unreachable or Startup Failure

| Scenario | Observable Symptom | Recovery Action |
|---|---|---|
| Preferred port `8000` busy | Electron allocates a free ephemeral loopback port dynamically (`BackendManager.prepareEndpoint`) | Automatic recovery; check **Settings -> Application** for active port status |
| Unexpected backend crash | Top banner displays `Backend Issue` + **Restart Backend** | Click **Restart Backend**; inspect `%APPDATA%\Personal Automation Bot\storage\logs\electron-shell.log` |
| Packaged `pab-backend.exe` missing | Banner reports missing executable inside `resources\backend` | Repair or reinstall via `Personal-Automation-Bot-Setup.exe` (your user data in `%APPDATA%` is safe) |
| Storage folder permission error | Backend prints `PAB_STARTUP_ERROR: Local storage directory is inaccessible` | Ensure `%APPDATA%\Personal Automation Bot` is writable and not blocked by Controlled Folder Access / AV |

---

## 2. Database Corruption & Recovery Flow

Personal Automation Bot protects SQLite data automatically during startup (`backend/app/database/initialization.py`):

1. **Startup Integrity Check**: Runs `PRAGMA integrity_check;` on `personal_automation_bot.db`.
2. **Quarantine First (Zero Silent Data Loss)**: If corrupted, `.db`, `-wal`, and `-shm` files are moved to `%APPDATA%\Personal Automation Bot\storage\backups\corrupted-<timestamp>.db`.
3. **Automatic Restore**:
   - If a verified healthy `pab-backup-*.db` exists, the latest healthy backup is restored automatically and recorded in `/api/v1/system/diagnostics`.
   - Otherwise, a clean database schema is initialized while keeping the quarantined artifact for manual forensic recovery.
4. **Manual Restore**: Open **Settings -> Application -> SQLite Backups & Recovery**, pick any verified snapshot, and confirm **Restore**. A safety `pre_restore` backup of the current DB is automatically saved first.

---

## 3. Provider, Network & Permission Errors

- **Ollama Offline / Model Missing**: Assistant displays offline notice cleanly without charging or switching to paid inference; start `ollama serve` or verify endpoint in **Settings -> AI Configuration**.
- **OAuth Expired / Revoked / Network Outage**: External integration calls return normalized non-crashing errors (`TOKEN_EXPIRED`, `PROVIDER_UNAVAILABLE`); click **Reconnect** in **Integrations** once network access is restored.
- **Unauthorized Filesystem Path / SSRF URL**: Blocked before tool execution by `PolicyEngine` or `BrowserSecurity` (`403 POLICY_DENIED` / `SSRF_BLOCKED`) cleanly without terminating the backend.
- **Support Bundle Export**: Click **Export Diagnostics** in **Settings -> Application** (`pab-diagnostics-*.json`) — secrets, keys, OAuth tokens, and local Windows profile paths (`~`) are scrubbed automatically.
