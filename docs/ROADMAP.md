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

## Phase 3 — Security, Approvals, Tool Registry & Settings UI *(Complete)*

- Implemented `backend/app/security/` (`policy_engine.py`, `risk_classifier.py`, `permission_manager.py`, `approval_manager.py`, `credential_manager.py`, `audit_manager.py`) and `core/security.py`
- Completed Phase 3.1 Security Review: authorization-versus-execution separation (`ExecutionAuthorization`), atomic single-use `Approval.consumed_at`, Windows path hardening, and immutable tool metadata updates
- Implemented `tools/base/` (`ToolInterface`, `ToolContext`, `ToolResult`) and `tools/registry.py`
- Implemented confined filesystem (`tools/filesystem/`) and `psutil` system monitoring (`tools/system/`) tools
- Implemented `backend/app/events/` (`EventManager`, `WebSocketManager`, `/ws`) and `desktop/src/services/websocket/websocket-client.ts`
- Built monochrome desktop `ApprovalDialog`, `ConfirmDialog`, `Toast`, `ErrorBoundary`, `LoadingScreen`, `Approvals`, `Tools`, and `Settings` pages

---

## Phase 4 — Free AI Providers & Provider Abstraction *(Current — Complete)*

- Implemented provider-independent abstraction layer in `backend/app/ai/` (`base.py`, `models.py`, `schemas.py`, `exceptions.py`, `configuration.py`, `response_normalizer.py`, `provider_registry.py`, `provider_factory.py`, `provider_manager.py`)
- Implemented local **Ollama** adapter (`providers/ollama/`) with `psutil` hardware-aware model advice, local-only tag enforcement, explicit-consent model pulls, unary/streaming chat, and JSON schema outputs
- Implemented optional **Google Gemini Free Tier** adapter (`providers/gemini/`) with Windows DPAPI key injection via `x-goog-api-key`, curated Free Tier model filtering, SSE streaming, structured JSON outputs, and normalized rate-limit/quota handling without paid fallback
- Added `ai_provider_configs` ORM model + Alembic migration `7473921755db`, `/api/v1/ai/*` endpoints, `ai.*` WebSocket events, monochrome `AIProviderSettings` UI inside `Settings`, and [AI_PROVIDER_GUIDE.md](AI_PROVIDER_GUIDE.md)

---

## Phase 5 — AI Assistant Orchestration, Workflow Engine, Tools & Integrations

- Implement assistant orchestration (`orchestrator.py`, `planner.py`, `context_manager.py`, `memory/`)
- Implement `backend/app/automation/` (`engine.py`, `executor.py`, `workflow.py`, `state_machine.py`, `dependency_resolver.py`, `retry_manager.py`, `cancellation.py`)
- Implement Playwright browser tools (`tools/browser/`) and Windows desktop automation (`tools/desktop/`)
- Implement external integrations (`integrations/gmail/`, `google_calendar/`, `github/`) and APScheduler (`scheduler/`)
- Build desktop `Assistant`, `Automations`, `History`, and `Integrations` pages and packaging configuration (`docs/DEPLOYMENT.md`)
