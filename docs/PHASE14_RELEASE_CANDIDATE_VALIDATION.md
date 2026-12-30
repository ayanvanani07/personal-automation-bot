# Phase 14 — Release Candidate & Real-World Validation (`0.14.0-rc.1`)

**Version Decision (`0.14.0-rc.1`)**:
- Prior verified baseline (`85dc880`): `0.13.0` (`Personal-Automation-Bot-Setup.exe`, SHA-256 `CFAF631CBC9095EA1CC0EE2D526DCF6F72E20867194583433FFFA4A91B284AE9`).
- During Phase 14 real-world validation, three startup/migration reliability improvements were fixed and verified before tagging the release candidate cleanly as **`0.14.0-rc.1`**:
  1. `backend/app/core/lifecycle.py`: Emits structured `PAB_STARTUP_ERROR:` messages when `STORAGE_DIR` is inaccessible or DB initialization fails.
  2. `backend/app/database/initialization.py`: Wraps failed Alembic `command.upgrade()` calls in `DatabaseInitializationError` while logging the exact pre-migration backup snapshot filename.
  3. `desktop/electron/main/backend-manager.ts` & `desktop/src/hooks/useBackendStatus.ts`: Eliminates premature `'disconnected'` offline banner flicker during cold startup (`connecting` state preservation + `1000ms` startup polling) and extracts `PAB_STARTUP_ERROR:` messages for UI diagnostics.

---

## Release Candidate Verification Summary

- **Fresh RC Installer (`0.14.0-rc.1`)**:
  - Path: `desktop/release/Personal-Automation-Bot-Setup.exe`
  - Size: `143,883,553` bytes (`NotSigned` / no CSC cert configured)
  - SHA-256: `4C740C022FECBDF227732376F5ADCC863B893F1C30D14426CE9CA3A5292D1F25`
  - Bundled Backend: `backend/dist/pab-backend/pab-backend.exe` (`16,264,569` bytes)
- **Tested on Windows 11 Host**:
  - Silent NSIS install (`Personal-Automation-Bot-Setup.exe /S`) -> Desktop & Start Menu shortcuts + HKCU Uninstall `DisplayVersion=0.14.0-rc.1` -> packaged backend execution targeting `%APPDATA%\Personal Automation Bot\storage` -> clean NSIS uninstall (`Uninstall Personal Automation Bot.exe /S`) verifying binaries, shortcuts, and Uninstall registry entries are removed while DB and backups remain preserved.
  - Native packaged Electron E2E test verifying `Personal Automation Bot.exe` + `resources/backend/pab-backend.exe`, occupied-port fallback, `contextIsolation`/`nodeIntegration` enforcement, mid-session backend crash detection + **Restart Backend** UI recovery, single backend child cleanup, and restart data persistence.
  - Real Chromium browser automation with SSRF block, local HTML navigation, untrusted content inspection, PNG screenshot capture, and session teardown; full `Workflow A/B/E` approval-gated organization; schema upgrade from Phase 10 (`e6d5701ecdb9`) -> `cf46c05aed63`; Windows DPAPI encrypted `.vault` persistence.
- **Environmental Boundaries (`NOT TESTED` / `BLOCKED BY ENVIRONMENT`)**:
  - Clean separate Windows 11 VM without Python or Node.js installed on host -> manual checklist provided in [CLEAN_INSTALLATION_TEST_GUIDE.md](CLEAN_INSTALLATION_TEST_GUIDE.md).
  - GUI installer-over-installer upgrade from a standalone prior `.exe` binary -> schema/data upgrade verified across `e6d5701ecdb9` / `4f5c5be70e7f` -> `cf46c05aed63`; manual procedure in [UPGRADE_VALIDATION_GUIDE.md](UPGRADE_VALIDATION_GUIDE.md).
  - Live Google (Gmail / Calendar) & GitHub OAuth APIs -> `GOOGLE_OAUTH_CLIENT_ID` and `GITHUB_OAUTH_CLIENT_SECRET` are absent on host (`EnvGoogleOAuth=False`, `EnvGithubOAuth=False`); procedure documented in [INTEGRATION_LIVE_TEST_GUIDE.md](INTEGRATION_LIVE_TEST_GUIDE.md).
  - Live local Ollama inference -> Ollama service not running (`OllamaRunning=False`).
  - Full 2-hour uninterrupted soak test -> 30-second sustained WebSocket + API session ran cleanly with stable RSS (`117.91 -> 121.74 MB`) and DB size (`770,048` bytes unchanged).
  - Authenticode code signing (`NotSigned`).
