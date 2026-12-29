# System Design

## 1. Runtime Topology

Personal Automation Bot runs locally on the user's Windows machine with two primary processes:

1. **Backend Service (`backend/app/main.py`)**:
   - FastAPI ASGI application served by Uvicorn on `127.0.0.1:8000` (configurable via `.env`).
   - Owns configuration (`core/config.py`), logging (`core/logging.py`), SQLite database connectivity (`database/session.py`), and HTTP/WebSocket endpoints (`api/`).
2. **Desktop Application (`desktop/electron/main/main.ts`)**:
   - Electron shell rendering the Vite/React SPA (`desktop/src/`).
   - `backend-manager.ts` checks `/api/v1/health` on startup. If an external dev backend (e.g., from `scripts/start-dev.ps1`) is already healthy, it attaches cleanly; otherwise it can spawn and supervise the backend from `backend/.venv` when configured or packaged.

---

## 2. Phase 1 Implemented Modules

### Desktop (`desktop/`)

- **`electron/main/main.ts`**: Application bootstrap entry point.
- **`electron/main/app-lifecycle.ts`**: Single-instance lock, window close handling, and backend cleanup on exit.
- **`electron/main/window.ts`**: Hardened `BrowserWindow` creation, dev/prod URL resolution, and external link protection.
- **`electron/main/backend-manager.ts`**: Health probing, backend status state tracking, and managed Python process spawning/teardown.
- **`electron/main/menu-manager.ts`**: Minimal cross-platform application menu with dev tools access during development.
- **`electron/preload/`**: `ipc-channels.ts`, `api-bridge.ts`, and `preload.ts` exposing `window.electronAPI`.
- **`electron/ipc/`**: `ipc-handlers.ts`, `app-handlers.ts`, and `system-handlers.ts` handling IPC queries cleanly.
- **`src/services/api/`**:
  - `api-config.ts`: Centralized base URL (`VITE_API_BASE_URL`), timeout, and endpoint definitions.
  - `api-errors.ts`: Normalized `ApiError` abstraction for network, timeout, and HTTP errors.
  - `api-client.ts`: Typed fetch client for `getHealth()` and `getSystemStatus()`.
- **`src/services/electron/electron-service.ts`**: Safe abstraction over `window.electronAPI` with browser fallback when inspecting Vite directly.
- **`src/hooks/useBackendStatus.ts`**: Shared polling/refresh hook used by layout indicators and the Dashboard.
- **`src/layouts/MainLayout/` & `src/components/`**: `Sidebar`, `Header`, `StatusIndicator` using component-scoped plain CSS and shared CSS design tokens (`src/styles/`).
- **`src/pages/Dashboard/`**: Phase 1 system readiness view displaying Electron runtime status, FastAPI health, and SQLite connectivity.

### Backend (`backend/`)

- **`app/core/`**:
  - `config.py`: `Settings` (`pydantic-settings`) loading `.env` and resolving `STORAGE_DIR` and SQLite `DATABASE_URL`.
  - `constants.py`: Service name, version, API prefix (`/api/v1`), and path defaults.
  - `logging.py`: Console + file logging setup writing to `storage/logs/backend.log`.
  - `exceptions.py`: Base `AppException` hierarchy and standardized JSON exception handlers.
  - `lifecycle.py`: Startup/shutdown lifecycle initializing storage folders, logging, and SQLite.
- **`app/database/`**:
  - `base.py`: SQLAlchemy 2.0 `DeclarativeBase` with constraint naming conventions.
  - `session.py`: SQLAlchemy engine, SQLite PRAGMA listener, `SessionLocal`, and `get_db()` dependency.
  - `initialization.py`: Directory preparation, `Base.metadata.create_all()`, and `SELECT 1` startup verification.
- **`app/api/`**:
  - `dependencies.py`: FastAPI request dependencies.
  - `router.py`: Registers `/api/v1` sub-routers.
  - `routes/health.py`: `GET /api/v1/health` reporting service health and database status.
  - `routes/system.py`: `GET /api/v1/system/status` reporting environment, Python runtime, OS, and DB connectivity.
- **`app/schemas/common.py`**: Pydantic models `HealthResponse`, `SystemStatusResponse`, and `ErrorResponse`.

---

## 3. Reserved Subsystems (Directories Prepared for Phase 2+)

The directory structure already establishes package boundaries for:
- **`app/ai/`**: Orchestrator, planner, router, context manager, response handler, prompt templates, and unified `providers/base.py` interface for cloud/local LLMs.
- **`app/automation/`**: DAG/dependency resolver, task manager, state machine, retry/cancellation managers, and execution engine.
- **`app/security/`**: Centralized policy engine, risk classifier, permission manager, approval manager, credential manager, and audit trail.
- **`app/tools/`**: Standard `ToolInterface` (`tools/base/`) implemented independently by `filesystem/`, `desktop/`, `browser/`, and `system/` tools.
- **`app/integrations/`**: Standard `IntegrationInterface` for Gmail, Google Calendar, and GitHub.
- **`app/scheduler/`**: APScheduler wrapper, triggers, and job persistence.
- **`app/memory/` & `app/events/`**: Memory managers and real-time WebSocket event streaming.
- **`app/models/`, `schemas/`, `services/`**: Domain persistence models, contracts, and business logic.

These packages intentionally contain only `__init__.py` markers in Phase 1 to preserve clean boundaries without premature implementation.

---

## 4. Visual Design Tokens & Typography

All UI modules, dialogs, notifications, and loading states must consume centralized CSS custom properties defined in `desktop/src/styles/variables.css` rather than hardcoded colors:

| Token | Value | Usage |
| --- | --- | --- |
| `--color-bg-primary` | `#111111` | Electron window & app canvas background |
| `--color-bg-secondary` | `#191919` | Sidebar and header surfaces |
| `--color-bg-card` | `#222222` | Dashboard and domain cards |
| `--color-bg-elevated` | `#292929` | Elevated controls, pills, active nav states |
| `--color-border` | `#333333` | Subtle surface dividers and borders |
| `--color-text-primary` | `#FFFFFF` | Primary text & monochrome primary accent |
| `--color-text-secondary` | `#A0A0A0` | Readable secondary text and labels |
| `--color-text-muted` | `#666666` | Disabled states and muted markers |
| `--color-danger` | `#DC4545` | Critical errors and destructive actions |
| `--font-heading` | `Poppins` | Headings (`h1`–`h4`, brand titles) |
| `--font-body` | `Inter` | Standard body and control copy |
| `--font-mono` | `JetBrains Mono` | Endpoints, versions, timestamps, runtime info |

