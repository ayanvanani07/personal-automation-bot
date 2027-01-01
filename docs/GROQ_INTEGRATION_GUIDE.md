# Groq Integration Guide (Phase 15.2.3)

Personal Automation Bot integrates **Groq** (`groq`) as an optional, high-speed free-tier cloud AI provider via the unified `AIProvider`, `AIProviderManager`, and `AIOrchestrator` architecture.

> **Free Tier Rate-Limit Notice**: GroqCloud's Free Developer Tier requires no credit card, **but enforces strict per-model limits**: typically ~`10–30 RPM`, `100–1,000 RPD`, **`8,000+ TPM`** (tokens per minute), and ~`200,000 TPD` (tokens per day). Because Free Tier TPM limits apply across system prompts, tool schemas, and reasoning output, large orchestration calls can hit short TPM cooldowns cleanly reported by the UI. Paid usage is never activated silently.

---

## 1. Diagnosing Common Groq Errors

| Rate-Limit / Error Category | Upstream Signal | Bot Handling | Resolution |
| --- | --- | --- | --- |
| **TPM Limit (`RATE_LIMIT_EXCEEDED`)** | `429` with `"tokens per minute (TPM)"` or `413` `"request too large"` (`x-ratelimit-limit-tokens: 8000`) | Automatically performs bounded retry with jitter ONLY for short transient bursts (`<= 6s` `retry-after`); persists `cooldown` countdown & `Retry` button for longer waits; `413` fails fast without wasting retries | Wait for the cooldown timer (`Retry` in UI), shorten prompt/context, or switch manually to Ollama |
| **RPM Limit (`RATE_LIMIT_EXCEEDED`)** | `429` with `"requests per minute (RPM)"` + `retry-after` header | Bounded exponential backoff + jitter (`<= 2` safe retries when wait `<= 6s`); otherwise enters timed cooldown cleanly without faking `CONNECTED` | Wait for `Retry` countdown or reduce burst frequency |
| **Daily Quota (`FREE_QUOTA_EXHAUSTED`)** | `429` with `"tokens per day (TPD)"` / `"requests per day (RPD)"` / `limit: 0` | **Never retries**; sets provider status to `QUOTA_EXHAUSTED` and fails closed cleanly | Wait for UTC midnight daily reset or switch manually to Ollama |
| **Reasoning Token Exhaustion (`INVALID_RESPONSE`)** | Reasoning models (`openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`) consume all `max_tokens` inside internal `reasoning` leaving `content` empty | Surfaces clear error explaining token exhaustion rather than returning blank output | Increase **Max Output Tokens** (e.g. `512–2048`) or leave blank for model default |
| **Deprecated Model (`MODEL_NOT_FOUND`)** | Retired models such as `llama-3.1-8b-instant` return `404` / deprecated | Auto-selects from live active `GET /models` inventory on `Connect Groq` / `Refresh Models`; flags stale selections as unavailable | Click **Connect Groq** or **Refresh Models** to load active models |

---

## 2. Live Model Discovery & Non-Chat Filtering

- Queries `GET https://api.groq.com/openai/v1/models` with header authentication (`Authorization: Bearer <key>`).
- Automatically excludes utility, audio, speech, and safety-classifier endpoints (`whisper-*`, `orpheus*`, `playai-tts`, `llama-prompt-guard*`, `llama-guard*`, `safeguard`) so only chat/completion models (such as `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`, `allam-2-7b`, or other active models on your org) are shown with their `owned_by`, `context_window`, and `output_token_limit` capabilities.
- Live rate-limit telemetry (`limit_requests`, `remaining_requests`, `reset_requests`, `limit_tokens`, `remaining_tokens`, `reset_tokens`) is surfaced non-sensitively inside provider status without exposing headers containing API keys.

---

## 3. Configuration & Credential Security

Open **Settings -> AI Configuration -> Groq**:

1. **API Key Vault Storage**: Keys (`gsk_...`) are saved encrypted via **Windows DPAPI** under `ai.groq.api_key` inside `storage/credentials.vault`. Keys can be replaced anytime or purged via **Remove Key** / **Disconnect**. Plaintext keys are never written to SQLite, logs, error payloads, diagnostics, or UI storage.
2. **Independent Settings**: Configure **Connection Timeout (s)**, **Inference Timeout (s)**, **Default Temperature**, **Max Output Tokens**, and **Stream Groq responses by default** (`PATCH /api/v1/ai/providers/groq`).
3. **Manual Provider Switching & No Silent Fallback**: Switch manually between **Ollama**, **Google Gemini**, and **Groq** in Settings or the **Assistant** workspace while preserving conversation history. A Groq rate limit or error never silently falls back to another provider behind your back.
4. **Orchestrator Security Boundary**:
   `User Request -> GroqProvider -> Structured Plan -> PlanValidator -> PermissionManager -> ApprovalManager -> AutomationEngine`
   Groq cannot execute shell commands, bypass tool allowlists, approve its own plans, or disable policy gates.
