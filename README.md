# Personal Automation Bot

A Windows-first personal desktop automation platform built as a modular monorepo combining an **Electron + React + Vite + TypeScript** desktop application with a **Python + FastAPI + SQLAlchemy + Alembic + SQLite** local backend.

> **Current Status — Phase 10 (External Integrations & Connected Services Complete)**
> Phase 10 integrates **Gmail**, **Google Calendar**, and **GitHub** via official REST APIs and OAuth 2.0 (`backend/app/integrations/`), encrypting all access/refresh tokens in the Windows DPAPI `CredentialManager` vault and tracking non-secret multi-account metadata and sync cursors in `integration_connections` / `integration_sync_states` (Alembic migration `e6d5701ecdb9`). Exposes 31 policy-gated tools in `ToolRegistry` (69 total tools), full AI orchestration support (`EMAIL_TASK`, `CALENDAR_TASK`, `GITHUB_TASK`, `MULTI_STEP_TASK`), `/api/v1/integrations/*` endpoints, 9 `integration.*` WebSocket events, and the monochrome **Integrations** desktop workspace alongside Phases 1–9.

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
- `GET /api/v1/tasks`, `POST /api/v1/tasks`, `GET /api/v1/tasks/{id}` — Task & ordered step persistence
- `GET /api/v1/approvals`, `POST /api/v1/approvals`, `POST /api/v1/approvals/{id}/approve|reject` — Approval queue & snapshot verification
- `GET /api/v1/tools`, `PATCH /api/v1/tools/{name}`, `POST /api/v1/tools/{name}/execute` — Tool registry & permission-gated execution
- `GET /api/v1/settings/credentials`, `PUT|DELETE /api/v1/settings/credentials/{key}` — Write-only DPAPI encrypted credentials
- `GET|PATCH /api/v1/ai/providers`, `POST /api/v1/ai/providers/{id}/test-connection`, `GET /api/v1/ai/models`, `POST /api/v1/ai/providers/ollama/models/pull`, `GET|PUT /api/v1/ai/configuration`, `POST /api/v1/ai/generate`, `POST /api/v1/ai/generate/stream` — Zero-cost AI provider configuration, discovery, and test inference
- `POST /api/v1/ai/understand`, `POST /api/v1/ai/plan`, `POST /api/v1/ai/chat`, `POST /api/v1/ai/conversations/{id}/continue`, `GET /api/v1/ai/plans`, `GET /api/v1/ai/plans/{id}`, `POST /api/v1/ai/plans/{id}/validate|cancel` — AI orchestration, clarification, and validated plan previews (no direct tool execution)
- `POST /api/v1/executions`, `GET /api/v1/executions`, `GET /api/v1/executions/{id}`, `GET /api/v1/executions/{id}/steps`, `POST /api/v1/executions/{id}/resume|cancel|retry`, `GET /api/v1/executions/{id}/logs` — Plan-driven automation execution lifecycle, single-use approvals, cancellation, safe retry, and audit logs
- `GET /api/v1/windows/session|applications|windows|filesystem/summary`, `POST /api/v1/windows/applications/refresh`, `POST|DELETE /api/v1/windows/applications/custom*` — Windows catalog discovery, custom exe registration, visible window inspection, and read-only workspace summaries
- `GET|POST|DELETE /api/v1/browser/sessions*`, `POST|DELETE /api/v1/browser/sessions/{id}/pages*`, `GET /api/v1/browser/sessions/{id}/content`, `GET /api/v1/browser/artifacts*` — Isolated Playwright Chromium session lifecycle, untrusted-marked page inspection, and confined screenshot/download artifacts
- `GET|POST /api/v1/schedules*`, `POST /api/v1/schedules/validate`, `POST /api/v1/schedules/propose|confirm`, `GET /api/v1/schedules/executions`, `POST /api/v1/schedules/{id}/pause|resume|enable|disable|cancel|trigger`, `GET /api/v1/schedules/{id}/next-run|executions` — Persistent APScheduler recurring/one-time workflows executed strictly via `AutomationEngine`
- `GET|POST|DELETE /api/v1/integrations*`, `POST|GET /api/v1/integrations/oauth/{provider}/*`, `GET|POST /api/v1/integrations/gmail/*`, `GET|POST|PATCH|DELETE /api/v1/integrations/google_calendar/*`, `GET|POST|PATCH /api/v1/integrations/github/*` — OAuth 2.0 multi-account integrations and approval-gated Gmail, Calendar, and GitHub operations
- `GET /api/v1/logs`, `WS /ws` — Audit logs and real-time event streaming

---

## Documentation

- [Architecture Overview](docs/ARCHITECTURE.md)
- [System Design](docs/SYSTEM_DESIGN.md)
- [Database Design](docs/DATABASE_DESIGN.md)
- [API Documentation](docs/API_DOCUMENTATION.md)
- [Security Baseline](docs/SECURITY.md)
- [AI Provider Guide](docs/AI_PROVIDER_GUIDE.md)
- [AI Orchestration Guide](docs/AI_ORCHESTRATION_GUIDE.md)
- [Automation Execution Guide](docs/AUTOMATION_EXECUTION_GUIDE.md)
- [Windows Automation Guide](docs/WINDOWS_AUTOMATION_GUIDE.md)
- [Browser Automation Guide](docs/BROWSER_AUTOMATION_GUIDE.md)
- [Scheduler & Recurring Workflows Guide](docs/SCHEDULER_GUIDE.md)
- [External Integrations Guide](docs/INTEGRATIONS_GUIDE.md)
- [Development Guide](docs/DEVELOPMENT.md)
- [Implementation Roadmap](docs/ROADMAP.md)

---

## License

MIT — see [LICENSE](LICENSE).
