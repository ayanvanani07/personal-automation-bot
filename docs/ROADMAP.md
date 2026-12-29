# Implementation Roadmap

## Phase 1 — Master Foundation *(Current — Complete)*

- Monorepo directory structure for `desktop/`, `backend/`, `storage/`, `scripts/`, and `docs/`
- Electron main process, window lifecycle, backend supervisor, allowlisted IPC handlers, and hardened sandboxed preload bridge
- React + Vite + TypeScript frontend shell, plain CSS design system, centralized API configuration/client, and Dashboard system readiness view
- FastAPI application factory, Pydantic settings, structured logging, lifespan lifecycle, `/api/v1/health`, and `/api/v1/system/status`
- SQLite initialization with SQLAlchemy 2.0 (`WAL` mode + foreign keys)
- Pytest test suite (unit, integration, API) and Windows PowerShell automation scripts

---

## Phase 2 — Core Persistence, Settings & Real-Time Events

- Implement SQLAlchemy domain models (`models/user.py`, `conversation.py`, `message.py`, `task.py`, `task_step.py`, `approval.py`, `tool.py`, `workflow.py`, `schedule.py`, `execution_log.py`, `app_setting.py`)
- Set up Alembic migrations in `backend/app/database/migrations/`
- Implement Pydantic schemas, service layer, and REST endpoints for conversations, tasks, settings, and logs
- Implement `backend/app/events/` and `desktop/src/services/websocket/websocket-client.ts`
- Add `docs/DATABASE_DESIGN.md` and `docs/API_DOCUMENTATION.md`

---

## Phase 3 — Security, Approvals & Tool Registry

- Implement `backend/app/security/` (`policy_engine.py`, `risk_classifier.py`, `permission_manager.py`, `approval_manager.py`, `credential_manager.py`, `audit_manager.py`)
- Implement `tools/base/` (`ToolInterface`, `ToolContext`, `ToolResult`) and `tools/registry.py`
- Implement safe filesystem (`tools/filesystem/`) and system info/monitoring (`tools/system/`) tools
- Build desktop `ApprovalDialog`, `ConfirmDialog`, `Toast`, `Approvals` page, and `Tools` page
- Add `docs/SECURITY.md`

---

## Phase 4 — Automation Engine & AI Orchestrator

- Implement `backend/app/automation/` (`engine.py`, `executor.py`, `workflow.py`, `state_machine.py`, `dependency_resolver.py`, `retry_manager.py`, `cancellation.py`)
- Implement `backend/app/ai/` (`orchestrator.py`, `planner.py`, `router.py`, `context_manager.py`, `response_handler.py`, prompts, and cloud/local provider adapters)
- Implement `backend/app/memory/`
- Build desktop `Assistant`, `Automations`, and `History` pages

---

## Phase 5 — Browser, Windows Desktop Control, Integrations & Scheduler

- Implement Playwright browser tools (`tools/browser/`)
- Implement Windows desktop automation (`tools/desktop/`)
- Implement external integrations (`integrations/gmail/`, `google_calendar/`, `github/`)
- Implement APScheduler service (`scheduler/`)
- Build desktop `Integrations` page, scheduler controls, and packaging configuration (`docs/DEPLOYMENT.md`)
