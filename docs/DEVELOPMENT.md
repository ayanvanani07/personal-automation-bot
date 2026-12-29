# Development Guide (Windows)

## 1. Prerequisites

- **Windows 10 / 11** with PowerShell 5.1+
- **Python 3.11+** (verified on Python 3.13)
- **Node.js 20+** (Node 22 LTS recommended; if using Node 26+ and Electron's `extract-zip` postinstall stalls, `scripts\setup.ps1` automatically extracts the verified zip from `%LOCALAPPDATA%\electron\Cache`) and **npm**
- **Git**

---

## 2. First-Time Setup

From the repository root (`d:\personal-automation-bot`), run:

```powershell
.\scripts\setup.ps1
```

What `setup.ps1` does:
1. Creates `backend\.venv` if it does not already exist.
2. Upgrades `pip` and installs `backend\requirements-dev.txt` (which includes `requirements.txt`).
3. Creates `backend\.env` from `backend\.env.example` if missing.
4. Ensures `storage\` subdirectories exist.
5. Installs `desktop\` npm dependencies via `npm install`.

---

## 3. Environment Configuration

Backend settings are configured in `backend\.env` (never commit this file). Defaults from `backend\.env.example`:

- `APP_ENV=development`
- `API_HOST=127.0.0.1`
- `API_PORT=8000`
- `LOG_LEVEL=INFO`
- `DATABASE_URL=` *(optional override; defaults to `sqlite:///.../storage/database/personal_automation_bot.db`)*
- `CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173"]`

Frontend API configuration lives in `desktop\src\services\api\api-config.ts` and supports `VITE_API_BASE_URL` (default `http://127.0.0.1:8000/api/v1`).

---

## 4. Running in Development

### Start Everything (Recommended)

```powershell
.\scripts\start-dev.ps1
```

This starts the FastAPI backend on `http://127.0.0.1:8000`, waits for `/api/v1/health`, then launches the Vite renderer + Electron desktop shell.

### Stop Dev Processes

```powershell
.\scripts\stop-dev.ps1
```

### Run Backend Only

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Run Desktop Only

```powershell
cd desktop
npm run dev
```

When launched standalone, Electron's `backend-manager.ts` automatically probes `127.0.0.1:8000` and spawns `backend\.venv` if the backend is not already running.

---

## 5. Testing, Linting & Building

Run all Phase 1 validations:

```powershell
.\scripts\test.ps1
```

Or run individual checks:

```powershell
# Backend tests & lint
cd backend
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check app tests

# Frontend typecheck, lint & build
cd desktop
npm run typecheck
npm run lint
npm run build
```

Production desktop build script:

```powershell
.\scripts\build.ps1
```
