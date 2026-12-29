# Personal Automation Bot

A Windows-first personal desktop automation platform built as a modular monorepo combining an **Electron + React + Vite + TypeScript** desktop application with a **Python + FastAPI + SQLAlchemy + SQLite** local backend.

> **Current Status — Phase 1 (Master Foundation Complete)**
> This repository currently establishes the verified directory architecture, startup foundation, SQLite initialization, secure Electron preload IPC bridge, centralized frontend API client, Windows PowerShell workflows, and foundational documentation. AI orchestration, automation tools, browser/desktop control, integrations, scheduling, and domain CRUD modules are intentionally structured and deferred to Phase 2+.

---

## Tech Stack

| Layer | Technology |
| --- | --- |
| Desktop Shell | Electron |
| Frontend UI | React, TypeScript, Vite, Plain CSS |
| Backend API | Python 3.13, FastAPI, Pydantic v2, Uvicorn |
| Persistence | SQLAlchemy 2.0, SQLite (WAL mode, FK constraints) |
| Browser Automation *(Phase 3+)* | Playwright |
| Scheduling *(Phase 4+)* | APScheduler |
| Testing | Pytest, FastAPI TestClient, TypeScript `tsc`, ESLint |

---

## Repository Structure

```text
personal-automation-bot/
├── desktop/                 # Electron + React + Vite TypeScript desktop application
│   ├── electron/            # Electron main process, preload bridge, IPC handlers, types
│   └── src/                 # React UI, layouts, pages, services, styles, hooks
├── backend/                 # Python FastAPI service & modular automation architecture
│   ├── app/                 # Core config, FastAPI routes, database, and future-phase packages
│   └── tests/               # Unit, integration, and API test suites
├── storage/                 # Git-ignored local SQLite DB, logs, artifacts, browser data, backups
├── scripts/                 # Windows PowerShell setup, dev, stop, test, and build scripts
└── docs/                    # Architecture, system design, development guide, and roadmap
```

---

## Quick Start (Windows)

### 1. Initial Setup

Run the setup script from the repository root in PowerShell:

```powershell
.\scripts\setup.ps1
```

This creates `backend\.venv`, installs Python dependencies, copies `backend\.env.example` to `backend\.env` if missing, ensures `storage\` directories exist, and installs `desktop\node_modules`.

### 2. Start Development Environment

```powershell
.\scripts\start-dev.ps1
```

To stop background dev processes cleanly:

```powershell
.\scripts\stop-dev.ps1
```

### 3. Run Validation & Tests

```powershell
.\scripts\test.ps1
```

To run production frontend/Electron build checks:

```powershell
.\scripts\build.ps1
```

---

## Phase 1 Foundation Endpoints

- `GET /` — Root service metadata
- `GET /api/v1/health` — Backend health & SQLite connection check
- `GET /api/v1/system/status` — Non-sensitive runtime status (version, platform, Python version, DB status)

---

## Documentation

- [Architecture Overview](docs/ARCHITECTURE.md)
- [System Design](docs/SYSTEM_DESIGN.md)
- [Development Guide](docs/DEVELOPMENT.md)
- [Implementation Roadmap](docs/ROADMAP.md)

---

## License

MIT — see [LICENSE](LICENSE).
