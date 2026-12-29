# Architecture Overview

## 1. Architectural Principles

Personal Automation Bot is organized as a **dual-application monorepo** separating the desktop presentation/OS shell (`desktop/`) from the local execution and intelligence service (`backend/`):

1. **Process Isolation**: Electron's main process manages native windowing and local backend lifecycle, the preload layer exposes a strictly typed and allowlisted IPC bridge, and the React renderer communicates with FastAPI over localhost HTTP (and WebSockets in future phases).
2. **Modular Domain Boundaries**: Backend subsystems (`ai/`, `automation/`, `security/`, `tools/`, `integrations/`, `scheduler/`, `memory/`, `events/`) are isolated packages with explicit interfaces rather than monolithic scripts.
3. **Layered Persistence & API**: SQLAlchemy ORM models (`models/`), Pydantic contracts (`schemas/`), business services (`services/`), and FastAPI endpoints (`api/routes/`) are strictly separated.
4. **Safety by Construction**: Desktop/browser/filesystem actions are decoupled from the execution engine and routed through centralized policy, risk classification, and approval workflows (implemented in Phase 2+).
5. **Local-First Storage**: All runtime data (SQLite database, logs, screenshots, downloads, reports, browser sessions, backups) lives under `storage/` and is excluded from version control.

---

## 2. Top-Level Monorepo Layout

| Path | Responsibility | Phase 1 State |
| --- | --- | --- |
| `desktop/electron/` | Electron main process, window lifecycle, backend supervision, preload & IPC | Implemented (startup, IPC, health supervision) |
| `desktop/src/` | React + Vite + TypeScript UI, plain CSS design system, centralized API client | Implemented (shell layout, Dashboard, health/status client) |
| `backend/app/core/` | Environment settings, logging, constants, exceptions, FastAPI lifespan | Implemented |
| `backend/app/database/` | SQLAlchemy base, SQLite session engine (WAL + FK pragmas), initialization | Implemented |
| `backend/app/api/` | Dependency injection, API router, `/health` and `/system/status` endpoints | Implemented (core health & system status) |
| `backend/app/ai/` | AI orchestration, planning, context management, hybrid cloud/local providers | Package structure created (implementation deferred) |
| `backend/app/automation/` | Workflow engine, executor, state machine, retries, cancellation | Package structure created (implementation deferred) |
| `backend/app/security/` | Policy engine, permissions, approval manager, risk classifier, audit | Package structure created (implementation deferred) |
| `backend/app/tools/` | Filesystem, desktop, browser, and system automation tools | Package structure created (implementation deferred) |
| `backend/app/integrations/` | External service connectors (Gmail, Google Calendar, GitHub) | Package structure created (implementation deferred) |
| `backend/app/scheduler/` | APScheduler job manager, triggers, persistence | Package structure created (implementation deferred) |
| `backend/app/memory/` | Conversation, user, and workflow memory stores | Package structure created (implementation deferred) |
| `backend/app/events/` | Event bus and WebSocket connection manager | Package structure created (implementation deferred) |
| `backend/app/models/`, `schemas/`, `services/` | Domain ORM models, Pydantic DTOs, business services | `schemas/common.py` active; domain files deferred |
| `backend/tests/` | Unit, integration, and API tests (`pytest`) | Active for Phase 1 foundation |
| `storage/` | Local SQLite DB, logs, artifacts, browser state, backups | Initialized and `.gitignore`-protected |
| `scripts/` | Windows PowerShell automation (`setup`, `start-dev`, `stop-dev`, `test`, `build`) | Implemented |

---

## 3. Desktop Security & IPC Model

```text
React Renderer (DOM / Sandbox)
   │  window.electronAPI.* (Typed Read-Only / Allowlisted Actions)
   ▼
Electron Preload (contextIsolation: true, nodeIntegration: false, sandbox: true)
   │  ipcRenderer.invoke(ALLOWED_CHANNELS)
   ▼
Electron Main Process (ipcMain handlers, window.ts, backend-manager.ts)
   │  Local HTTP health/lifecycle management
   ▼
FastAPI Backend (127.0.0.1:8000) ──▶ SQLite (storage/database/)
```

- **No raw `ipcRenderer` exposure**: `preload.ts` uses `contextBridge.exposeInMainWorld('electronAPI', apiBridge)` over explicitly defined channel constants in `ipc-channels.ts`.
- **Sandboxed renderer**: `webPreferences` enforces `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, and `webSecurity: true`.
- **Bundled preload**: `electron/preload/preload.ts` is bundled into CommonJS (`dist-electron/preload.cjs`) with `esbuild` so multi-file preload imports execute cleanly inside Electron's sandbox.

---

## 4. Database & Storage Architecture

- **Engine**: SQLite via SQLAlchemy 2.0 (`sqlite:///.../storage/database/personal_automation_bot.db` by default).
- **Pragmas**: `PRAGMA foreign_keys = ON` and `PRAGMA journal_mode = WAL` enabled on every connection for referential integrity and concurrent read safety.
- **Initialization**: Handled cleanly inside FastAPI's `lifespan` hook (`core/lifecycle.py` -> `database/initialization.py`), ensuring storage directories exist and verifying connectivity at startup.

---

## 5. Official Visual Design System

The desktop shell and React UI enforce a strict dark monochrome visual identity across all current and future screens:

- **Surface & Text Palette**: `#111111` (primary), `#191919` (secondary), `#222222` (cards), `#292929` (elevated), `#333333` (borders), `#FFFFFF` (primary text & primary accent), `#A0A0A0` (secondary text), `#666666` (muted), `#DC4545` (critical/destructive).
- **Typography**: Self-hosted `Poppins` for headings, `Inter` for body copy, and `JetBrains Mono` for technical metadata.
- **Centralized Tokens**: Defined in `desktop/src/styles/variables.css` with a reserved `[data-theme='light']` override layer for future extensibility (no theme switcher UI exposed).

