# Implementation Roadmap

## Phase 1 — Master Foundation *(Complete)*

- Monorepo directory structure for `desktop/`, `backend/`, `storage/`, `scripts/`, and `docs/`
- Electron main process, window lifecycle, backend supervisor, allowlisted IPC handlers, and hardened sandboxed preload bridge
- React 18 + Vite + TypeScript frontend shell, plain CSS foundation, centralized API client, and Dashboard system readiness view
- FastAPI application factory, Pydantic settings, logging, lifespan lifecycle, `/api/v1/health`, and `/api/v1/system/status`
- Windows PowerShell automation scripts and initial test setup

---

## Phase 2 — Backend Infrastructure, Database & Monochrome Design System *(Complete)*

- SQLAlchemy 2.x typed ORM architecture (`UTCDateTime`, UUID primary keys, SQLite WAL + FK pragmas, `session_scope()`)
- 10 foundational models: `AppSetting`, `Conversation`, `Message`, `Task`, `TaskStep`, `Approval`, `ExecutionLog`, `Tool`, `Workflow`, `Schedule`
- Alembic integration (`alembic.ini`, `env.py`, initial migration, safe pre-Alembic database migration bridging)
- Pydantic v2 schemas (`common`, `settings`, `conversation`, `task`, `approval`, `tool`, `automation`)
- Reusable service layer (`settings_service`, `conversation_service`, `task_service`) with status transition validation and secret-key protection
- REST endpoints for settings, conversations, messages, and tasks with pagination, filtering, `404`/`422` handling, and request correlation logging
- Official dark monochrome design system (`#111111`–`#292929`, `#FFFFFF`, `#A0A0A0`, `#666666`, `#333333`, `#DC4545`) and self-hosted `Poppins`, `Inter`, and `JetBrains Mono` fonts
- Comprehensive unit, integration, migration, and API test suite + documentation (`DATABASE_DESIGN.md`, `API_DOCUMENTATION.md`, `SECURITY.md`)

---

## Phase 3 — Security, Approvals, Tool Registry & Settings UI *(Current — Complete)*

- Implemented `backend/app/security/` (`policy_engine.py`, `risk_classifier.py`, `permission_manager.py`, `approval_manager.py`, `credential_manager.py`, `audit_manager.py`) and `core/security.py`
- Implemented `tools/base/` (`ToolInterface`, `ToolContext`, `ToolResult`) and `tools/registry.py`
- Implemented confined filesystem (`tools/filesystem/`) and `psutil` system monitoring (`tools/system/`) tools
- Implemented `backend/app/events/` (`EventManager`, `WebSocketManager`, `/ws`) and `desktop/src/services/websocket/websocket-client.ts`
- Built monochrome desktop `ApprovalDialog`, `ConfirmDialog`, `Toast`, `ErrorBoundary`, `LoadingScreen`, `Approvals`, `Tools`, and `Settings` pages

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
