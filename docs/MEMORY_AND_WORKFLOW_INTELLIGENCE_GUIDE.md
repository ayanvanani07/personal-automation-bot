# Phase 11 — Memory System & Workflow Intelligence Guide

Personal Automation Bot combines a user-controlled structured memory subsystem (`backend/app/memory/`) with a grounded workflow intelligence engine (`backend/app/workflow_intelligence/`), enabling the assistant to recall approved preferences and project contexts, detect recurring automation routines from real executions, suggest reusable workflows, and collect user feedback—without weakening Phase 3–10 security boundaries or requiring paid AI services.

---

## 1. Architecture Overview

```text
Memory Subsystem (backend/app/memory/)
  ├── MemoryPolicyEngine  ──▶ Blocks secrets/PII, isolates untrusted external integrations, enforces approval
  ├── MemoryClassifier    ──▶ Classifies user_preferences, personal_context, project_memory, workflow_memory, temporary_context
  ├── MemoryValidator     ──▶ Canonical whitespace normalization, SHA-256 content_hash deduplication, bounds
  ├── MemoryDecay         ──▶ Temporary context TTL expiration & smooth exponential recency weighting
  ├── MemoryRetriever     ──▶ SQLite-compatible multi-factor ranking (keywords, importance, recency, intent)
  └── MemoryContextBuilder──▶ Bounded, injection-isolated <memory_context_data> for AIOrchestrator

Workflow Intelligence (backend/app/workflow_intelligence/)
  ├── WorkflowPatternDetector ──▶ canonical SHA-256 sequence signatures across real AutomationExecutions
  ├── WorkflowOptimizer       ──▶ Grounded reusable, scheduled, and reliability proposals (no fabricated metrics)
  ├── WorkflowRecommender     ──▶ Unique recommendation_key deduplication, explicit accept/dismiss state machine
  ├── WorkflowTemplateService ──▶ Reusable Workflow CRUD + validated execution via PlanValidator -> AutomationEngine
  ├── WorkflowFeedbackService ──▶ Post-execution user ratings & notes (never modifies PolicyEngine/RiskClassifier)
  └── WorkflowMetricsService  ──▶ Execution completion rates, tool frequencies, and recurring error telemetry
```

---

## 2. Structured Memory Categories

| Category | Persistence & Approval Default | Typical Content |
| --- | --- | --- |
| `user_preferences` | Persistent; approval policy applies | Preferred confirmation habits, workspace defaults, formatting styles |
| `personal_context` | Persistent; approval policy applies | User-approved everyday working tools and environment habits |
| `project_memory` | Persistent; approval policy applies | Repository locations, tech stacks, project-specific guidelines |
| `workflow_memory` | Persistent; approval policy applies | Verified multi-step sequences and reusable automation patterns |
| `temporary_context` | Short-lived; auto-expires via TTL | Active conversation scratch context (`memory.temporary_ttl_seconds`, default `86400`s) |
| `system_knowledge` | Strictly isolated (read-only) | Live counts of registered tools, connected integrations, and enabled workflows — never mixed into personal `memories` rows |

---

## 3. Security & Privacy Boundaries

1. **Zero-Secret Storage (`SENSITIVE_CONTENT_BLOCKED`)**: `MemoryPolicyEngine` scans titles and bodies to reject API keys (`AIza...`, `sk-...`, `ghp_...`, `github_pat_...`), JWTs, Bearer headers, PEM private keys, `password=` assignments, and sensitive numeric PII (`422 SENSITIVE_CONTENT_BLOCKED`). Secrets belong strictly in the Windows DPAPI vault (`storage/credentials.vault`).
2. **Untrusted Source Isolation**: Automated extraction never creates approved persistent memories from `source_type="integration"` (Gmail, Calendar, GitHub) or messages flagged untrusted (`403 MEMORY_POLICY_DENIED`).
3. **Instruction Priority & Prompt-Injection Defense**: `ContextBuilder` & `PromptManager` isolate retrieved memories inside `<memory_context_data>` and `<workflow_context_data>`, neutralize fake XML delimiter tags (`strip_prompt_delimiter_tags`), and enforce that current `<user_request_data>` always overrides stored memories.
4. **Memory Never Grants Authorization**: Stored memories and saved reusable workflows cannot approve tools, skip `PermissionManager`, bypass `PolicyEngine` confinement, or invoke tools directly.
5. **Irreversible Deletion & Private Audit Logs**: `MemoryAccessLog` stores only `memory_id`, `access_type`, `access_source`, and `accessed_at` (zero memory content). Deleting a memory (`DELETE /api/v1/memory/{id}`) removes the database row and cascades its access logs so deleted memories cannot reappear from cached context, and `memory.*` WebSocket events omit plaintext content.

---

## 4. Workflow Pattern Detection & Grounded Recommendations

- **Real Execution Grounding**: `WorkflowPatternDetector` examines completed/partial/failed `AutomationExecution` records in bounded batches (`workflow_min_pattern_occurrences`, default `2`). Unrelated tool runs never merge into one pattern.
- **Deduplicated & Dismissible Suggestions**: `WorkflowRecommender` tracks each suggestion under a unique `recommendation_key`. Accepting a recommendation saves a `Workflow` template (`enabled=True`) **without automatically running it**. Dismissing a recommendation permanently prevents regenerating the same suggestion.
- **Safe Workflow Launches**: Running a reusable `Workflow` (`POST /api/v1/workflow-intelligence/workflows/{id}/run`) compiles its stored steps into a fresh `AIPlan` validated through live `PlanValidator` checks and executes strictly via `AutomationEngine.create_execution()` — pausing at `AWAITING_APPROVAL` whenever any step requires approval.

---

## 5. Configuration & User Controls (`/api/v1/memory/settings`)

Runtime memory preferences persist through the centralized `AppSetting` store (`settings_service`):
- `memory.enabled`: Toggle personal memory creation and AI retrieval.
- `memory.auto_extract_enabled`: Toggle bounded automatic candidate extraction when `AutomationExecution` finishes.
- `memory.require_approval_for_persistent`: Hold automatically extracted persistent candidates as unapproved (`is_user_approved=false`) until confirmed by the user.
- `memory.temporary_ttl_seconds`: Expiration deadline in seconds for temporary context (`>= 60`).
- `memory.retention_days`: Retention window for unapproved extracted candidates.

---

## 6. API Endpoints & Desktop Workspaces

- **Memory API (`/api/v1/memory`)**: `GET ""`, `POST ""`, `GET /{id}`, `PATCH /{id}`, `DELETE /{id}`, `POST /{id}/archive`, `POST /{id}/restore`, `GET /categories`, `GET /search`, `GET /statistics`, `GET|PUT /settings`, `POST /extract`, `POST /cleanup`, `DELETE /temporary?confirm=true`, `POST /clear-all`.
- **Workflow Intelligence API (`/api/v1/workflow-intelligence`)**: `GET /overview`, `POST /analyze`, `GET /patterns`, `GET /patterns/{id}`, `GET /recommendations`, `POST /recommendations/{id}/accept`, `POST /recommendations/{id}/dismiss`, `GET|POST /feedback`, `GET /analytics`, `GET|POST /workflows`, `PATCH|DELETE /workflows/{id}`, `POST /workflows/{id}/run`.
- **Desktop Workspaces**: Monochrome **Memory** (`desktop/src/pages/Memory/`) and **Intelligence** (`desktop/src/pages/WorkflowIntelligence/`) workspaces subscribing to live `memory.*` and `workflow.*` WebSocket events.

---

## 7. Troubleshooting

- **`422 SENSITIVE_CONTENT_BLOCKED`**: Remove tokens, passwords, or keys from memory text and store secrets in **Settings -> Credential Vault**.
- **`403 MEMORY_DISABLED`**: Re-enable memory in **Memory -> Preferences & Retention** (`PUT /api/v1/memory/settings`).
- **Missing Expected Pattern**: Patterns require at least `WORKFLOW_MIN_PATTERN_OCCURRENCES` (default `2`) executions sharing the same canonical tool sequence & parameter structure; click **Analyze Execution History** after runs finish.
- **No AI Context Injection From Pending Memory**: Extracted persistent memories with `is_user_approved=false` remain held until approved in **Memory -> Pending**.
