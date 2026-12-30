# AI Orchestration, Intent Understanding & Structured Planning Guide

Personal Automation Bot separates **AI planning and explanation** cleanly from **security policy evaluation** and **tool execution**. In Phase 5, natural-language user requests are classified, contextualized, turned into structured tool-step proposals via the active zero-cost AI provider, and strictly validated server-side before being presented in the desktop UI.

> **Important Scope Boundary**: The AI orchestration layer (`backend/app/ai/orchestration/`) does **not** execute automation steps directly. AI orchestration cannot call `ToolRegistry.execute_authorized()`, import `app.automation`, spawn subprocesses, modify permissions, or approve its own actions. Execution of validated plans is handled independently by the Phase 6 engine documented in [AUTOMATION_EXECUTION_GUIDE.md](AUTOMATION_EXECUTION_GUIDE.md).

---

## 1. Orchestration Architecture (`backend/app/ai/orchestration/`)

```text
User Instruction (Assistant UI / REST API)
   │
   ▼
AIOrchestrator
   ├── OrchestrationConversationManager ──▶ Conversations & Messages (SQLite)
   ├── ContextBuilder                    ──▶ Bounded, injection-safe history + collected params
   ├── ToolDiscoveryService              ──▶ Read-only ToolCatalogPort (enabled schemas only)
   ├── IntentClassifier + PromptManager  ──▶ ModelRouter ──▶ Phase 4 AIProviderManager
   ├── StructuredPlanner                 ──▶ JSON proposal from active Ollama / Gemini Free Tier
   ├── PlanValidator                     ──▶ Server schema, DAG cycle, RiskClassifier & PolicyEngine
   └── ResponseGenerator                 ──▶ User-friendly summary, clarification, or block explanation
```

### Core Modules
- **`orchestrator.py`**: Coordinates `/understand`, `/plan`, `/chat`, `/conversations/{id}/continue`, `/plans/{id}/validate`, and `/plans/{id}/cancel`, emitting `ai.*` WebSocket events and sanitized `AuditManager` logs.
- **`intent_classifier.py`**: Uses AI structured JSON output via `ModelRouter` plus schema and clarification validation across 14 normalized `OrchestrationIntent` categories.
- **`context_builder.py`**: Loads recent messages cleanly (`MAX_HISTORY_MESSAGES = 12`, `MAX_MESSAGE_CHARS = 2000`, `MAX_TOTAL_HISTORY_CHARS = 10000`), merges previously collected parameters and active task summaries, redacts credentials, and escapes delimiter tags (`neutralize_untrusted_text`).
- **`prompt_manager.py`**: Maintains versioned system prompts (`1.0.0`) with explicit security boundaries separating system instructions from `<user_request_data>`, `<conversation_history_data>`, and `<tool_catalog_data>`.
- **`tool_discovery.py`**: Reads enabled tool definitions via `ToolCatalogPort` and filters to the minimum tool subset relevant to the classified intent (no secrets or internal handlers exposed).
- **`planner.py`**: Requests structured plan proposals formatted strictly against allowed schemas and merges non-secret collected parameters.
- **`plan_validator.py`**: Re-validates every step deterministically on the server without trusting LLM-supplied risk labels or approval flags.
- **`model_router.py`**: Calls Phase 4's `AIProviderManager` using the selected free provider (`ollama` by default, optional `gemini` Free Tier) with zero automatic paid fallback.
- **`response_generator.py`**: Produces truthful status explanations clearly distinguishing AI proposals, validated plans, approval-gated actions, blocked actions, and unavailable future-phase capabilities.

---

## 2. Intent Classification Categories

Supported `OrchestrationIntent` values:
- `GENERAL_QUESTION`
- `OPEN_APPLICATION` *(classified cleanly; tool execution deferred to future phase)*
- `FILE_OPERATION`
- `DIRECTORY_OPERATION`
- `SYSTEM_INFORMATION`
- `PROCESS_INFORMATION`
- `BROWSER_TASK` *(classified cleanly; tool execution deferred to future phase)*
- `EMAIL_TASK` *(classified cleanly; integration deferred to future phase)*
- `CALENDAR_TASK` *(classified cleanly; integration deferred to future phase)*
- `REMINDER_TASK` *(classified cleanly; scheduler deferred to future phase)*
- `WORKFLOW_REQUEST`
- `MULTI_STEP_TASK`
- `CLARIFICATION_REQUIRED`
- `UNSUPPORTED_REQUEST`

---

## 3. Structured Plan Format & Validation Rules

Persisted `AIPlan` records contain an `id`, `conversation_id`, `intent`, `confidence`, `user_request`, `summary`, `user_explanation`, `status`, `estimated_complexity`, clarification metadata (`requires_clarification`, `clarification_question`, `collected_parameters`, `missing_parameters`), and ordered `AIPlanStep` items (`step_id`, `sequence`, `tool_name`, `description`, `parameters`, `depends_on`, server-computed `risk_level`, `policy_decision`, `requires_approval`, `policy_reason`, `validation_status`).

### Server-Side Enforcement (`PlanValidator`)
Every proposed plan is checked deterministically:
1. Bounds: `<= 12` steps and `<= 32,768` bytes of serialized step payloads (`PLAN_TOO_LARGE`).
2. Unique valid `step_id` identifiers (`PLAN_VALIDATION_FAILED` on duplicates/invalid format).
3. `tool_name` exists in `ToolRegistry` (`UNKNOWN_TOOL`) and is enabled in SQLite (`TOOL_DISABLED`).
4. Parameters contain only schema-defined keys, include all required fields, and pass `ToolInterface.validate_parameters()` (`INVALID_TOOL_PARAMETERS`).
5. Dependencies reference valid steps with zero cycles via topological DAG verification (`INVALID_PLAN_DEPENDENCY`).
6. `PermissionSecurityEvaluator` (`PermissionManager` -> `RiskClassifier` + `PolicyEngine` in read-only mode) recalculates `risk_level`, `policy_decision`, and `requires_approval`:
   - Any `DENY` step marks the plan `blocked` (`is_validated=false`).
   - Any `REQUIRE_APPROVAL` step marks the plan `awaiting_approval` (`is_validated=true`).
   - Safe `ALLOW` steps mark the plan `validated` (`is_validated=true`).

---

## 4. Clarification Handling

When instructions omit critical targets or actions (e.g., `"Delete the old files."` without specifying a directory or path), orchestration:
- Does **not** invent paths, filenames, or destinations.
- Persists an `AIPlan` in `clarification_required` status storing `collected_parameters` and `missing_parameters`.
- Emits `ai.clarification_required` over `/ws` and returns a single focused clarification question.
- Preserves prior turns and collected parameters when continuing via `POST /api/v1/ai/conversations/{conversation_id}/continue`.

---

## 5. Orchestration API Endpoints (`/api/v1/ai`)

- `POST /api/v1/ai/understand`: Classify intent, extract entities, check clarification needs, and list relevant tools.
- `POST /api/v1/ai/plan`: Generate, validate, and persist a structured plan (`422` on schema/dependency/unsupported errors, `403` on disabled tools).
- `POST /api/v1/ai/chat`: Run conversational chat or plan orchestration and persist user + assistant messages.
- `POST /api/v1/ai/conversations/{conversation_id}/continue`: Continue an active dialogue or clarify a pending plan.
- `GET /api/v1/ai/plans`: List persisted structured plans with optional `conversation_id` and `status` filters.
- `GET /api/v1/ai/plans/{plan_id}`: Retrieve a persisted plan and ordered validated steps.
- `POST /api/v1/ai/plans/{plan_id}/validate`: Deterministically re-validate a persisted plan against current `ToolRegistry` and security policies.
- `POST /api/v1/ai/plans/{plan_id}/cancel`: Cancel a proposed or validated plan cleanly.
