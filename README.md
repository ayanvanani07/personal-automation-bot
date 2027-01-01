# Personal Automation Bot

A Windows-first personal desktop automation platform built as a modular monorepo combining an **Electron + React + Vite + TypeScript** desktop application with a **Python + FastAPI + SQLAlchemy + Alembic + SQLite** local backend.

> **Current Status — Phase 15.2.3 Groq Diagnostics & Remediation Complete (`0.14.0-rc.1`)**
> Phase 15.2.3 completes full **Groq** free-tier diagnostics, rate-limit handling, cooldown telemetry, and live integration validation alongside **Ollama** (local primary) and **Google Gemini** (free tier), plus **OpenRouter** (`:free` / `openrouter/free` models only) via the unified `AIProvider` & `AIOrchestrator` architecture—complete with HTTP 429/413 RPM/TPM/RPD/TPD classification, `retry-after` and `x-ratelimit-*` parsing, bounded retry with jitter (zero daily quota retry), reasoning-model budget guards, `prompt-guard`/`safeguard`/`whisper` filtering, cooldown countdown + Retry UI, DPAPI storage, and orchestrator plan validation. See [Groq Integration Guide](docs/GROQ_INTEGRATION_GUIDE.md), [Gemini Integration Guide](docs/GEMINI_INTEGRATION_GUIDE.md), and [Ollama Integration Guide](docs/OLLAMA_INTEGRATION_GUIDE.md).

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
- `POST /api/v1/conversations`, `GET /api/v1/conversations`, `GET /api/v1/conversations/{id}`, `PATCH /api/v1/conversations/{id}`, `POST /api/v1/conversations/{id}/clear`, `DELETE /api/v1/conversations/{id}`, `GET /api/v1/conversations/{id}/messages` — Conversation & chronological message persistence, clearing, and audit-safe deletion/archiving
- `GET /api/v1/tasks`, `POST /api/v1/tasks`, `GET /api/v1/tasks/{id}` — Task & ordered step persistence
- `GET /api/v1/approvals`, `POST /api/v1/approvals`, `POST /api/v1/approvals/{id}/approve|reject` — Approval queue & snapshot verification
- `GET /api/v1/tools`, `PATCH /api/v1/tools/{name}`, `POST /api/v1/tools/{name}/execute` — Tool registry & permission-gated execution
- `GET /api/v1/settings/credentials`, `PUT|DELETE /api/v1/settings/credentials/{key}` — Write-only DPAPI encrypted credentials
- `GET|PATCH /api/v1/ai/providers`, `POST /api/v1/ai/providers/{id}/connect`, `POST /api/v1/ai/providers/{id}/test-connection`, `POST /api/v1/ai/providers/{id}/disconnect`, `GET /api/v1/ai/models` (`?include_all=true`), `POST /api/v1/ai/providers/ollama/models/pull|pull/start`, `GET /api/v1/ai/providers/ollama/models/pull/{pull_id}`, `POST /api/v1/ai/providers/ollama/models/pull/{pull_id}/cancel`, `DELETE|POST /api/v1/ai/providers/{id}/models(/delete)`, `GET|PUT /api/v1/ai/configuration`, `POST /api/v1/ai/generate`, `POST /api/v1/ai/generate/stream` — Multi-provider zero-cost AI configuration (`ollama`, `gemini`, `groq`, `openrouter` with strict pricing verification and explicit free-only toggle confirmation), tracked local model pulls/deletes, disconnect, explicit cloud fallback, and cancellable inference
- `POST /api/v1/ai/understand`, `POST /api/v1/ai/plan`, `POST /api/v1/ai/chat`, `POST /api/v1/ai/conversations/{id}/continue`, `GET /api/v1/ai/plans`, `GET /api/v1/ai/plans/{id}`, `POST /api/v1/ai/plans/{id}/validate|cancel` — AI orchestration, clarification, and validated plan previews (no direct tool execution)
- `POST /api/v1/executions`, `GET /api/v1/executions`, `GET /api/v1/executions/{id}`, `DELETE /api/v1/executions/{id}`, `GET /api/v1/executions/{id}/steps`, `POST /api/v1/executions/{id}/resume|cancel|retry`, `GET /api/v1/executions/{id}/logs` — Plan-driven automation execution lifecycle, single-use approvals, cancellation, safe retry, terminal cleanup, and audit logs
- `GET /api/v1/windows/session|applications|windows|filesystem/summary`, `POST /api/v1/windows/applications/refresh`, `POST|DELETE /api/v1/windows/applications/custom*` — Windows catalog discovery, custom exe registration, visible window inspection, and read-only workspace summaries
- `GET|POST|DELETE /api/v1/browser/sessions*`, `POST|DELETE /api/v1/browser/sessions/{id}/pages*`, `GET /api/v1/browser/sessions/{id}/content`, `GET /api/v1/browser/artifacts*` — Isolated Playwright Chromium session lifecycle, untrusted-marked page inspection, and confined screenshot/download artifacts
- `GET|POST /api/v1/schedules*`, `POST /api/v1/schedules/validate`, `POST /api/v1/schedules/propose|confirm`, `GET /api/v1/schedules/executions`, `POST /api/v1/schedules/{id}/pause|resume|enable|disable|cancel|trigger`, `GET /api/v1/schedules/{id}/next-run|executions` — Persistent APScheduler recurring/one-time workflows executed strictly via `AutomationEngine`
- `GET|POST|DELETE /api/v1/integrations*`, `POST|GET /api/v1/integrations/oauth/{provider}/*`, `GET|POST /api/v1/integrations/gmail/*`, `GET|POST|PATCH|DELETE /api/v1/integrations/google_calendar/*`, `GET|POST|PATCH /api/v1/integrations/github/*` — OAuth 2.0 multi-account integrations and approval-gated Gmail, Calendar, and GitHub operations
- `GET|POST|PATCH|DELETE /api/v1/memory*`, `GET /api/v1/memory/categories|search|statistics`, `GET|PUT /api/v1/memory/settings`, `POST /api/v1/memory/extract|cleanup|clear-all`, `DELETE /api/v1/memory/temporary` — User-controlled persistent & temporary memory with secret rejection, TTL expiration, and isolated system knowledge
- `GET /api/v1/workflow-intelligence/overview|patterns|recommendations|feedback|analytics`, `POST /api/v1/workflow-intelligence/analyze`, `POST /api/v1/workflow-intelligence/recommendations/{id}/accept|dismiss`, `GET|POST|PATCH|DELETE /api/v1/workflow-intelligence/workflows*`, `POST /api/v1/workflow-intelligence/workflows/{id}/run` — Pattern detection, grounded workflow suggestions, reusable template launches via `AutomationEngine`, and execution feedback
- `GET /api/v1/logs`, `WS /ws` — Audit logs and real-time event streaming

---

## Documentation

- [Architecture Overview](docs/ARCHITECTURE.md)
- [System Design](docs/SYSTEM_DESIGN.md)
- [Database Design](docs/DATABASE_DESIGN.md)
- [API Documentation](docs/API_DOCUMENTATION.md)
- [Security Baseline](docs/SECURITY.md)
- [Threat Model](docs/THREAT_MODEL.md)
- [Phase 15 Security Audit Report](docs/PHASE15_SECURITY_AUDIT_REPORT.md)
- [Phase 15.1 Security Remediation Report](docs/PHASE15_1_SECURITY_REMEDIATION_REPORT.md)
- [Phase 15.2 Multi-Provider AI Report](docs/PHASE15_2_MULTI_PROVIDER_AI_REPORT.md)
- [Dependency Security Remediation](docs/DEPENDENCY_SECURITY_REMEDIATION.md)
- [Browser SSRF Remediation](docs/BROWSER_SSRF_REMEDIATION.md)
- [Security Testing Guide](docs/SECURITY_TESTING_GUIDE.md)
- [Two-Hour Stability Test Report](docs/TWO_HOUR_STABILITY_TEST_REPORT.md)
- [Clean Windows 11 VM Verification](docs/CLEAN_WINDOWS11_VM_VERIFICATION.md)
- [Live External Integration Verification](docs/LIVE_INTEGRATION_VERIFICATION.md)
- [Authenticode Signing Readiness](docs/AUTHENTICODE_SIGNING_READINESS.md)
- [AI Provider Guide](docs/AI_PROVIDER_GUIDE.md)
- [Ollama Integration Guide](docs/OLLAMA_INTEGRATION_GUIDE.md)
- [Gemini Integration Guide](docs/GEMINI_INTEGRATION_GUIDE.md)
- [Groq Integration Guide](docs/GROQ_INTEGRATION_GUIDE.md)
- [OpenRouter Integration Guide](docs/OPENROUTER_INTEGRATION_GUIDE.md)
- [Unified AI Provider Audit Report](docs/UNIFIED_AI_PROVIDER_AUDIT_REPORT.md)
- [AI Orchestration Guide](docs/AI_ORCHESTRATION_GUIDE.md)
- [Automation Execution Guide](docs/AUTOMATION_EXECUTION_GUIDE.md)
- [Windows Automation Guide](docs/WINDOWS_AUTOMATION_GUIDE.md)
- [Browser Automation Guide](docs/BROWSER_AUTOMATION_GUIDE.md)
- [Scheduler & Recurring Workflows Guide](docs/SCHEDULER_GUIDE.md)
- [External Integrations Guide](docs/INTEGRATIONS_GUIDE.md)
- [Memory & Workflow Intelligence Guide](docs/MEMORY_AND_WORKFLOW_INTELLIGENCE_GUIDE.md)
- [Phase 12 UI Functionality Guide](docs/PHASE12_UI_FUNCTIONALITY_GUIDE.md)
- [Phase 12.5 UI/UX Refinement Guide](docs/PHASE12_5_UI_UX_REFINEMENT_GUIDE.md)
- [Phase 13 Production Readiness Guide](docs/PHASE13_PRODUCTION_READINESS_GUIDE.md)
- [Phase 14 Release Candidate Validation](docs/PHASE14_RELEASE_CANDIDATE_VALIDATION.md)
- [Release Candidate Test Report](docs/RELEASE_CANDIDATE_TEST_REPORT.md)
- [Clean Installation Test Guide](docs/CLEAN_INSTALLATION_TEST_GUIDE.md)
- [Upgrade Validation Guide](docs/UPGRADE_VALIDATION_GUIDE.md)
- [Live External Integration Test Guide](docs/INTEGRATION_LIVE_TEST_GUIDE.md)
- [Production Recovery Guide](docs/PRODUCTION_RECOVERY_GUIDE.md)
- [Windows Installation Guide](docs/INSTALLATION_GUIDE.md)
- [User Guide](docs/USER_GUIDE.md)
- [Troubleshooting Guide](docs/TROUBLESHOOTING.md)
- [Release Engineering Guide](docs/RELEASE_GUIDE.md)
- [Development Guide](docs/DEVELOPMENT.md)
- [Implementation Roadmap](docs/ROADMAP.md)

---

## License

MIT — see [LICENSE](LICENSE).
