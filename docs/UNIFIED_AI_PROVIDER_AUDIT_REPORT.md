# Unified Multi-Provider AI Audit Report (Phase 15.3)

**Scope**: Comprehensive technical, architectural, lifecycle, model-routing, security, concurrency, streaming/cancellation, and desktop UI hardening audit across **Ollama**, **Google Gemini**, **Groq**, and **OpenRouter** (`v0.14.0-rc.1`).

---

## 1. Architecture & Integration Audit Summary

All four providers operate strictly through a single shared backbone:
`AIProvider` (`base.py`) -> `AIProviderRegistry` -> `AIProviderFactory` -> `AIProviderManager` -> `ModelRouter` -> `AIOrchestrator` (`PlanValidator`, `RiskClassifier`, `PolicyEngine`) -> `AutomationEngine` / `ToolRegistry.execute_authorized()`.

Zero duplicate orchestrators, parallel credential vaults, or direct AI-to-tool execution paths exist.

---

## 2. Confirmed Defects Discovered & Fixed

| # | Area | Defect Observed During Audit | Hardening Fix Implemented |
| --- | --- | --- | --- |
| 1 | **Explicit Disconnect Lifecycle** | Disconnecting Ollama (`POST /providers/ollama/disconnect`) set `connection_status = "disconnected"` while leaving `is_enabled = True`, allowing subsequent `/generate`, `/generate/stream`, and `/chat` calls to execute against Ollama anyway. | Added internal `user_disconnected` lifecycle flag persisted on `Disconnect`, enforced inside `AIProviderManager.ensure_row_selectable()` (`403 PROVIDER_DISABLED`), and cleared only upon explicit `/connect`, `/test-connection`, or `PATCH {"is_enabled": true}`. |
| 2 | **Vault Credential Sync** | Removing or updating `ai.<provider>.api_key` via `DELETE/PUT /api/v1/settings/credentials/{key}` mutated Windows DPAPI vault without synchronizing `ai_provider_configs`, leaving stale `CONNECTED` / `is_available=True` state. | Added `sync_provider_after_credential_change()` wired into `settings.py` credential routes plus defensive `has_api_key` verification inside `to_provider_status_response()` and `ensure_row_selectable()` (`UNCONFIGURED` / `PROVIDER_NOT_CONFIGURED`). |
| 3 | **Concurrency & In-Flight Probe Races** | Concurrent `Disconnect` or key removal during slow async `test_provider_connection`, `discover_models`, `generate`, or `ModelRouter` execution could be overwritten when the finishing probe persisted `CONNECTED`. | Introduced monotonic `state_revision` counter inside `INTERNAL_PROVIDER_CONFIG_KEYS` checked against refreshed DB state (`db.expire` / `db.refresh`) before committing async probe/discovery/generation health transitions. |
| 4 | **Gemini Error & Cooldown Parity** | `GeminiClient` lacked shared `Retry-After`/`X-RateLimit-*` cooldown telemetry, HTTP `408`/`413` mappings, `MAX_TOKENS` empty-text diagnostics, and bounded transient retries present in `OpenAICompatClient`. | Shared rate-limit header parsers from `openai_compat.py` into `GeminiClient`, added bounded jittered retries (`429` short RPM/`408`/`5xx` — never retrying `401`/`403`/billing/`404`/`413`/daily quota), mapped `408`/`413`, and surfaced `cooldown_until`/`retry_after_seconds` cleanly. |
| 5 | **Streaming Completion Frames** | Multi-provider SSE streams splitting `finish_reason` and trailing `usage` chunks could emit duplicate `done=True` frames; trailing empty Ollama NDJSON lines after `done=True` shifted `chunks[-1].done` to `False`; client SSE parser checked raw `JSON.parse` without guarding `[DONE]`. | Unified single-completion-frame emission across `OpenAICompatClient`, `OpenRouterClient`, `GeminiClient`, and `OllamaClient`, plus `[DONE]` & duplicate `'done'` guards in desktop `apiClient.streamAITest`. |
| 6 | **Stale Model Availability Feedback** | Upstream `MODEL_NOT_FOUND` / `MODEL_NOT_AVAILABLE` generation errors left `installed_models` marking the stale model available until manual refresh, and OpenRouter warning banner mislabeled pricing blocks as deprecation. | Evicted failing `selected_model` from `installed_models` inside `record_provider_failure_from_error`, and tailored OpenRouter vs Gemini/Groq unavailable-model warning copy in `AIProviderSettings.tsx`. |
| 7 | **Desktop Abort & Event Sync** | `AIProviderSettings.tsx` lacked unmount abort cleanup on active test streams, and `Assistant.tsx` did not subscribe to `ai.provider_connection_failed`, `ai.provider_quota_exhausted`, or `ai.model_availability_changed`. | Added `useEffect` unmount `AbortController` cleanup across `AIProviderSettings.tsx` and `Assistant.tsx`, aborted in-flight chat requests on provider switch, and subscribed `Assistant.tsx` to all AI health/availability WebSocket events. |

---

## 3. Provider Feature & Security Parity Matrix

| Capability / Control | Ollama | Google Gemini | Groq | OpenRouter |
| --- | --- | --- | --- | --- |
| **Endpoint Policy** | Loopback HTTP only (SSRF-guarded) | HTTPS required remotely | HTTPS required remotely | HTTPS required remotely |
| **Auth Mechanism** | Local only (`NO KEY`) | `x-goog-api-key` (DPAPI) | `Authorization: Bearer` (DPAPI) | `Authorization: Bearer` + App Headers (DPAPI) |
| **Free / Cost Protection** | Reject `:cloud` tags | Curated Free Tier allowlist + metadata | Non-chat models excluded | Strict `$0` verified pricing (`free_models_only=True` default; confirmed opt-out) |
| **Timeouts, Temp, Max Tokens** | Per-provider | Per-provider | Per-provider | Per-provider + capability/limit clamping |
| **Streaming & Single `done` Guard** | NDJSON | SSE (`?alt=sse`) | SSE | SSE |
| **Transient Bounded Retry / Cooldown** | N/A (local) | Shared `408`/`429`/`5xx` + `cooldown_until` | Shared `408`/`429`/`5xx` + `cooldown_until` | Shared `408`/`429`/`5xx` + `cooldown_until` |
| **Disconnect Blocks Execution** | Yes (`user_disconnected`) | Yes (purges DPAPI key) | Yes (purges DPAPI key) | Yes (purges DPAPI key) |
| **Direct Tool Execution Allowed** | Never (`PlanValidator` + `PolicyEngine`) | Never | Never | Never |

---

## 4. Remaining Risks & Provider Limitations
1. **External Cloud Live Coverage**: Live API calls against Google Gemini (`AIza*`) and OpenRouter (`sk-or-v1-*`) remain `BLOCKED` on this developer workstation due to absent live credentials in environment/vault (Groq and Ollama live verification succeeded in Phases 15.2.3 and 15.2.1 respectively).
2. **In-Memory Ollama Pull Tracking**: Active Ollama pull job progress maps (`_PULL_JOBS`) remain in-process and do not survive hard backend crashes mid-download (Ollama daemon itself resumes cleanly on next pull).
3. **Upstream Free-Tier Volatility**: Cloud free-tier RPM/RPD caps and rotating OpenRouter `:free` inventories change externally over time; runtime catalog refreshes and explicit error telemetry keep users informed without paid fallbacks.
