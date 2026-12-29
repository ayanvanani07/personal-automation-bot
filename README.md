# Personal Automation Bot

A Windows-first personal desktop automation platform built as a modular monorepo combining an **Electron + React + Vite + TypeScript** desktop application with a **Python + FastAPI + SQLAlchemy + Alembic + SQLite** local backend.

> **Current Status — Phase 2 (Backend Infrastructure, Database Architecture & Monochrome Design System Complete)**
> Phase 2 adds SQLAlchemy 2.x ORM models, Alembic migrations, typed Pydantic v2 schemas, reusable services, REST endpoints (`/settings`, `/conversations`, `/tasks`), request correlation logging, comprehensive pytest coverage, and the official dark monochrome design system (`#111111`–`#292929`, Poppins/Inter/JetBrains Mono). AI orchestration, automation tools, browser/desktop control, and external integrations remain cleanly reserved for Phase 3+.

---

## Tech Stack

| Layer | Technology |
| --- | --- |
| Desktop Shell | Electron |
| Frontend UI | React 18, TypeScript, Vite, Plain CSS (Dark Monochrome Design System) |
| Typography | Self-hosted Poppins, Inter, JetBrains Mono |
| Backend API | Python 3.13, FastAPI, Pydantic v2, Uvicorn |
| Persistence | SQLAlchemy 2.x, Alembic, SQLite (WAL mode, FK constraints) |
| Browser Automation *(Phase 5)* | Playwright |
| Scheduling *(Phase 5)* | APScheduler |
| Testing | Pytest, FastAPI TestClient, Ruff, TypeScript `tsc`, ESLint |

---

## Repository Structure

```text
personal-automation-bot/
├── desktop/                 # Electron + React + Vite TypeScript desktop application
│   ├── electron/            # Electron main process, preload bridge, IPC handlers, types
│   └── src/                 # Monochrome UI shell, layouts, Dashboard, services, styles, hooks
├── backend/                 # Python FastAPI service & modular automation architecture
│   ├── app/                 # Core config, API routes, models, schemas, services, migrations
│   └── tests/               # Unit, integration, migration, and API test suites
├── storage/                 # Git-ignored local SQLite DB, logs, artifacts, browser data, backups
├── scripts/                 # Windows PowerShell setup, dev, stop, test, and build scripts
└── docs/                    # Architecture, database, API, security, dev guide, and roadmap
```

---

## Quick Start (Windows)

### 1. Initial Setup

```powershell
.\scripts\setup.ps1
```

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

---

## Implemented API Endpoints (`/api/v1`)

- `GET /` — Root service metadata
- `GET /api/v1/health` — Backend health & SQLite connection check
- `GET /api/v1/system/status` — Non-sensitive runtime status
- `GET /api/v1/settings`, `GET /api/v1/settings/{key}`, `PUT /api/v1/settings/{key}` — Typed non-secret settings
- `POST /api/v1/conversations`, `GET /api/v1/conversations`, `GET /api/v1/conversations/{id}`, `PATCH /api/v1/conversations/{id}`, `GET /api/v1/conversations/{id}/messages` — Conversation & chronological message persistence
- `POST /api/v1/tasks`, `GET /api/v1/tasks`, `GET /api/v1/tasks/{id}` — Task & ordered step persistence

---

## Documentation

- [Architecture Overview](docs/ARCHITECTURE.md)
- [System Design](docs/SYSTEM_DESIGN.md)
- [Database Design](docs/DATABASE_DESIGN.md)
- [API Documentation](docs/API_DOCUMENTATION.md)
- [Security Baseline](docs/SECURITY.md)
- [Development Guide](docs/DEVELOPMENT.md)
- [Implementation Roadmap](docs/ROADMAP.md)

---

## License

MIT — see [LICENSE](LICENSE).
