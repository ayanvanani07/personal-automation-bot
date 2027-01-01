# OpenRouter Integration Guide (Phase 15.2.4)

Personal Automation Bot integrates **OpenRouter** (`openrouter`) as an optional cloud multi-model gateway through the shared `AIProvider`, `AIProviderFactory`, `AIProviderManager`, and `AIOrchestrator` architecture (`https://openrouter.ai/api/v1`).

> **Zero-Cost Default Guarantee (`free_models_only=true`)**: By default, OpenRouter only permits models positively verified as `$0` across prompt, completion, and request charges in current `GET /api/v1/models` pricing metadata. Models with missing, incomplete, ambiguous, dynamic (`-1`), or non-zero pricing are **blocked**, even when `"free"` or `":free"` appears in their model ID or display name. Paid OpenRouter models are unlocked only via an explicit user configuration change with confirmation and never act as automatic fallback targets.

---

## 1. Secure API Key Configuration (`Windows DPAPI`)

1. Sign in to **OpenRouter** ([https://openrouter.ai/](https://openrouter.ai/)) and generate an API key (`sk-or-v1-...`) without adding prepaid credits if using free models exclusively.
2. In **Settings -> AI Configuration -> OpenRouter**, paste your key into **OpenRouter API key** and click **Save Key** (`PATCH /api/v1/ai/providers/openrouter`).
3. Keys are encrypted via **Windows DPAPI** under `ai.openrouter.api_key` inside `storage/credentials.vault` and never stored in SQLite, `.env`, logs, error responses, React state, or diagnostics exports.
4. Click **Replace Key** at any time to rotate credentials, **Remove Key** to delete only the stored key (`clear_api_key: true`), or **Disconnect** (`POST /api/v1/ai/providers/openrouter/disconnect`) to disconnect and purge the key atomically.

---

## 2. Dynamic Model Discovery & Pricing Classification

Click **Connect OpenRouter**, **Test Connection**, or **Refresh Models** to query `GET https://openrouter.ai/api/v1/models` (and `GET /api/v1/ai/providers/openrouter/models?include_all=true` in the desktop UI). Each discovered model surfaces:

- **Identity & Provider**: Model ID, human-readable name, upstream provider owner (`owned_by`), and description.
- **Capabilities & Limits**: Context window length, maximum output token limit (`top_provider.max_completion_tokens`), input/output modalities (`architecture.input_modalities` / `output_modalities`), tool-calling support (`supported_parameters` containing `tools` / `tool_choice`), streaming support, and structured JSON output support (`response_format` / `structured_outputs`).
- **Four Clear Model Classifications**:
  1. **Free ($0 Verified)** (`free_verified`): `pricing.prompt == 0`, `pricing.completion == 0`, and all additional reported fee fields equal `0`. Selectable by default.
  2. **Paid** (`paid`): Any positive per-token, per-request, image, web-search, or reasoning charge (`> 0`). Blocked (`403 PAID_PROVIDER_BLOCKED`) while `free_models_only=true`.
  3. **Pricing Unavailable** (`pricing_unavailable`): Missing, null, empty, non-numeric, partial, or dynamic/negative sentinel (`-1`) pricing. **Rejected unconditionally** from safe selection, never labeled as free.
  4. **Unavailable** (`is_available=false`): Marked inactive upstream (`active: false`). Unselectable.

### Explicit Paid Mode Opt-In (`free_models_only`)

- Unchecking **Free models only ($0 verified pricing required)** in Settings opens a confirmation dialog (`confirm_allow_paid_models=true` required via `PATCH /api/v1/ai/providers/openrouter`).
- Switching `free_models_only` on or off **never silently alters your `selected_model`**.
- Pre-generation revalidation re-checks `/api/v1/models` pricing whenever cached catalog metadata is missing or older than the 300-second cache TTL.
- Even when paid OpenRouter models are unlocked manually, **automatic paid fallback remains disabled (`allow_paid_fallback=false`)**: local Ollama failures never trigger silent or fallback requests against paid OpenRouter models.

---

## 3. Request Configuration, Headers & Graceful Parameter Adaptation

- **Attribution Headers**: Outbound OpenRouter requests send application-controlled `HTTP-Referer`, `X-OpenRouter-Title`, and `X-Title` headers (`Personal Automation Bot`) and reject header-injection attempts in provider config JSON (`assert_safe_provider_configuration`). Local machine hostnames and usernames are never included.
- **Per-Provider Controls**: Configure **Connection Timeout (s)** (default `15s`), **Inference Timeout (s)** (default `60s`), **Temperature**, **Max Output Tokens**, and **Stream responses by default**.
- **Unsupported Parameter Handling**: `OpenRouterClient` clamps `max_tokens` to the model's `output_token_limit`, omits optional parameters absent from `supported_parameters` (such as `temperature` or `response_format` when unsupported—falling back cleanly to JSON instructions for parsing), and performs one bounded retry on HTTP `400` parameter-rejection errors **without ever changing the selected model**.

---

## 4. Error Classification, Rate Limits & Cooldown Recovery

| Upstream Signal | Bot Error Code | Retry Policy & User Guidance |
| --- | --- | --- |
| **HTTP `401`** | `AUTHENTICATION_FAILED` (`401`) | Never retried; verify or replace API key in Settings. |
| **HTTP `402` or `403` credit/billing limit** | `PAID_PROVIDER_BLOCKED` (`403`) | Never retried; insufficient credits or zero-cost restriction active. |
| **HTTP `403` access policy** | `AUTHENTICATION_FAILED` (`403`) | Never retried; key permission or moderation access denied. |
| **HTTP `404` / unavailable endpoints** | `MODEL_NOT_FOUND` (`404`) | Never retried; refresh models and select an active model. |
| **HTTP `408` timeout** | `REQUEST_TIMEOUT` (`504`) | Bounded transient retry (`<= 1`) with backoff before failing cleanly. |
| **HTTP `413` oversized request** | `UNSUPPORTED_CAPABILITY` (`422`) or `RATE_LIMIT_EXCEEDED` | Never retried; shorten prompt or conversation context. |
| **HTTP `429` transient RPM/concurrency** | `RATE_LIMIT_EXCEEDED` (`429`) | Parses `Retry-After` & Unix/duration `X-RateLimit-Reset`; retries up to `2` times with backoff+jitter when wait `<= 6s`, else persists live `cooldown` countdown and **Retry OpenRouter** action. |
| **HTTP `429` daily free-tier quota (RPD/TPD)** | `FREE_QUOTA_EXHAUSTED` (`429`) | Never retried; marks `QUOTA_EXHAUSTED` cleanly and preserves manual control (switch manually to Ollama if desired). |
| **HTTP `500–599` upstream errors** | `PROVIDER_UNAVAILABLE` (`503`) | Bounded transient retry (`<= 1`); never auto-switches to paid models. |
| **Client cancellation** | `asyncio.CancelledError` / `AbortError` | Immediately stops pending waits or open SSE streams cleanly (`Cancel Request` button in UI). |

---

## 5. Orchestration Security Boundary

`User Instruction -> AIOrchestrator (ModelRouter -> OpenRouterProvider) -> Structured Plan -> PlanValidator -> PermissionManager -> ApprovalManager -> AutomationEngine`

OpenRouter cannot invoke `ToolRegistry.execute_authorized()`, spawn processes, inspect private credentials, bypass `PolicyEngine` confinement, or weaken `RiskClassifier` evaluations.
