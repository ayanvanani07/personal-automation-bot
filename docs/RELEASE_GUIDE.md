# Release Engineering Guide — Personal Automation Bot

This guide documents building, verifying, and releasing Personal Automation Bot for Windows 11 (`0.14.0-rc.1`).

---

## 1. Local Full Packaging (Windows 11)

Prerequisites:
- Python 3.13 virtual environment (`backend\.venv` with `pyinstaller` and `backend\requirements-dev.txt`)
- Node.js 22+ with `desktop\node_modules` (`npm ci`)

Run the end-to-end build & packaging pipeline:

```powershell
.\scripts\build.ps1 -Package
```

This performs:
1. FastAPI application import verification
2. PyInstaller bundle build (`backend\backend.spec` -> `backend\dist\pab-backend\pab-backend.exe`), asserting zero `.env`, `.db`, or `.vault` files are bundled
3. Desktop TypeScript check, Vite production build, and Electron main/preload bundle (`desktop\npm run build`)
4. Windows NSIS installer generation (`desktop\electron-builder.yml` -> `desktop\release\Personal-Automation-Bot-Setup.exe`)

Generate SHA-256 verification checksum:

```powershell
Get-FileHash desktop\release\Personal-Automation-Bot-Setup.exe -Algorithm SHA256
```

---

## 2. Automated Verification Matrix

Run full validation before cutting any release tag:

```powershell
.\scripts\test.ps1
Push-Location backend; .\.venv\Scripts\python.exe -m pytest tests/unit/test_phase13_production_readiness.py tests/unit/test_phase15_security_audit.py tests/unit/test_phase15_1_browser_ssrf.py tests/unit/test_phase15_2_multi_provider_ai.py tests/api/test_phase15_2_ai_api.py tests/e2e/test_native_electron_app.py -v; Pop-Location
npm --prefix desktop audit --omit=dev
```

Verify the GitHub Actions workflow `.github/workflows/windows-release.yml` runs cleanly on `main` / release tags (`v*`) and uploads:
- `desktop/release/Personal-Automation-Bot-Setup.exe`
- `desktop/release/Personal-Automation-Bot-Setup.exe.sha256`

---

## 3. Release Checklist

1. Bump `APP_VERSION` (`backend/app/core/constants.py`), `backend/.env.example`, `desktop/package.json`, and desktop footer metadata consistently.
2. Confirm clean Alembic head (`alembic heads` reports single linear head).
3. Verify `.\scripts\test.ps1` exits `0` across Pytest, Ruff, TypeScript, ESLint, and Vite/Electron builds.
4. Build `Personal-Automation-Bot-Setup.exe` via `.\scripts\build.ps1 -Package` and confirm `test_native_electron_app.py` passes against `win-unpacked\Personal Automation Bot.exe`.
5. Run final Phase 15 release gates where environment prerequisites exist: clean Windows 11 VM validation ([CLEAN_WINDOWS11_VM_VERIFICATION.md](CLEAN_WINDOWS11_VM_VERIFICATION.md)), 2-hour unattended soak (`.\scripts\run-two-hour-soak.ps1 -DurationMinutes 120 -IntervalSeconds 60`), live OAuth/Ollama checks ([LIVE_INTEGRATION_VERIFICATION.md](LIVE_INTEGRATION_VERIFICATION.md)), and Authenticode signing ([AUTHENTICODE_SIGNING_READINESS.md](AUTHENTICODE_SIGNING_READINESS.md)).
6. Record known production boundaries accurately in release notes (e.g., unsigned executable unless an Authenticode certificate is supplied via CI secrets, and manual SmartScreen prompt when unsigned).
