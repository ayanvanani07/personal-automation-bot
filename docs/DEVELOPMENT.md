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

Or manually set up the backend:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -r requirements-dev.txt
```

---

## 3. Environment Configuration

Backend settings are configured in `backend\.env` (never commit this file). Defaults from `backend\.env.example`:

- `APP_NAME="Personal Automation Bot"`
- `APP_ENV=development`
- `APP_VERSION=0.2.0`
- `API_HOST=127.0.0.1`
- `API_PORT=8000`
- `API_PREFIX=/api/v1`
- `LOG_LEVEL=INFO`
- `AUTO_RUN_MIGRATIONS=true`
- `DATABASE_URL=` *(optional override; defaults to `sqlite:///.../storage/database/personal_automation_bot.db`)*
- `CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173"]`

Frontend API configuration lives in `desktop\src\services\api\api-config.ts` and supports `VITE_API_BASE_URL` (default `http://127.0.0.1:8000/api/v1`).

---

## 4. Database Migrations (Alembic)

Run migrations manually from `backend\` inside `.venv`:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1

# Apply all migrations
alembic upgrade head

# Roll back one migration
alembic downgrade -1

# Generate a new migration after model edits
alembic revision --autogenerate -m "describe_schema_change"
```

---

## 5. Running in Development

### Start Everything (Recommended)

```powershell
.\scripts\start-dev.ps1
```

### Stop Dev Processes

```powershell
.\scripts\stop-dev.ps1
```

### Run Backend Only

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload
```

### Run Desktop Only

```powershell
cd desktop
npm run dev
```

---

## 6. Testing, Linting & Building

Run all automated validations:

```powershell
.\scripts\test.ps1
```

Or run individual checks:

```powershell
# Backend tests & lint
cd backend
.\.venv\Scripts\Activate.ps1
pytest -v
ruff check app tests

# Frontend typecheck, lint & build
cd desktop
npm run typecheck
npm run lint
npm run build
```

Production build check script:

```powershell
.\scripts\build.ps1
```

---

## 7. Monochrome Design System Usage Conventions

All frontend components and pages must consume centralized tokens from `desktop/src/styles/variables.css`:

- **Surfaces**: `--color-bg-primary` (`#111111`), `--color-bg-secondary` (`#191919`), `--color-surface` / `--color-bg-card` (`#222222`), `--color-surface-elevated` / `--color-bg-elevated` (`#292929`).
- **Text & Borders**: `--color-text-primary` (`#FFFFFF`), `--color-text-secondary` (`#A0A0A0`), `--color-text-muted` (`#666666`), `--color-border` (`#333333`).
- **Accents**: `--color-accent` (`#FFFFFF`) and `--color-critical` / `--color-danger` (`#DC4545`, reserved strictly for critical errors and destructive confirmations).
- **Fonts**: `--font-heading` (`Poppins`), `--font-body` (`Inter`), `--font-mono` (`JetBrains Mono`), loaded locally via `@fontsource/*`.
- **Component CSS**: Use component-scoped `.css` files (`ComponentName.css`) and CSS custom properties — never hardcode hex colors inside components.
