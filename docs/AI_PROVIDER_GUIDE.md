# AI Provider Guide (Multi-Provider Zero-Cost Policy)

Personal Automation Bot supports **four independent AI providers** unified behind `AIProvider`, `AIProviderManager`, and `AIOrchestrator`, while enforcing a strict **Zero-Cost AI Policy** (no mandatory credits, subscriptions, prepaid balances, or automatic paid upgrades).

---

## 1. Supported AI Providers Overview

| Provider | ID | Deployment | Credential Vault Key | Zero-Cost Policy Enforcement |
| --- | --- | --- | --- | --- |
| **Ollama** *(Default Primary)* | `ollama` | Local (`http://127.0.0.1:11434`) | None required | Loopback SSRF-locked local runtime; `:cloud` proxy tags blocked |
| **Google Gemini** | `gemini` | Cloud (`generativelanguage.googleapis.com/v1beta`) | `ai.gemini.api_key` | Live `/v1beta/models` discovery (Flash / Flash-Lite / Hydrogen free tier); deprecated (`1.0`/`1.5`) & paid (`Pro`/`Ultra`/`Imagen`/`Veo`) blocked |
| **Groq** | `groq` | Cloud (`https://api.groq.com/openai/v1`) | `ai.groq.api_key` | Chat endpoints without billing activation; audio/TTS endpoints filtered; org RPM/TPM/TPD limits apply |
| **OpenRouter** | `openrouter` | Cloud (`https://openrouter.ai/api/v1`) | `ai.openrouter.api_key` | Strictly restricted to `:free` and `openrouter/free` models verified at `$0` prompt & completion pricing |

### Strict Zero-Cost & Routing Rules
- **Default Provider**: `ollama` is configured and selected out of the box (`FREE_LOCAL`).
- **No Silent Cloud or Paid Fallback**: `cloud_fallback_enabled` is **`false` by default** and `allow_paid_fallback` is **`false`**. Requests to Ollama fail closed (`CONNECTION_FAILED`) unless you explicitly switch providers or explicitly opt into an approved free-tier cloud fallback in **Settings -> AI Configuration**.
- **Security Separation**: No AI provider can execute tools directly. All proposed plans pass through `PlanValidator`, `RiskClassifier`, `PolicyEngine`, and single-use `ApprovalManager` gates.

> **Important Note on Local Cost**: Local Ollama inference incurs **\$0 in API charges**, using local CPU/RAM/GPU resources, electricity, and disk space for downloaded weights.

---

## 2. Ollama Setup (Primary Local AI)

Official documentation: [https://docs.ollama.com/](https://docs.ollama.com/) | Detailed setup & troubleshooting: [Ollama Integration Guide](OLLAMA_INTEGRATION_GUIDE.md)

1. Download and install Ollama for Windows from [https://ollama.com/download/windows](https://ollama.com/download/windows).
2. Ensure the local daemon is running (`http://127.0.0.1:11434` default):
   ```powershell
   ollama serve
   ```
3. Pull a local model via terminal (`ollama pull llama3.2:1b` or `ollama pull llama3.2:3b`) **or** open **Settings -> AI Configuration -> Ollama Local Model Manager**, approve a confirmed download with tracked progress & safe cancellation, or delete unused models with explicit confirmation.
4. Click **Connect** or **Test Connection** on the Ollama card and configure connection timeout, inference timeout, default temperature, max tokens, or streaming preferences. Remote `:cloud` tags and non-loopback endpoints remain blocked under the local-only security policy.

| System RAM | Recommended Models | Approx. Download |
| --- | --- | --- |
| `< 8 GB` RAM | `qwen2.5:1.5b`, `llama3.2:1b` | ~1.0–1.3 GB |
| `8–15 GB` RAM | `llama3.2:3b` | ~2.0 GB |
| `>= 16 GB` RAM | `qwen2.5:7b`, `llama3.1:8b` | ~4.7–4.9 GB |

---

## 3. Google Gemini Setup (Free Tier)

Official documentation: [https://ai.google.dev/gemini-api/docs](https://ai.google.dev/gemini-api/docs) · Setup & troubleshooting: [Gemini Integration Guide](GEMINI_INTEGRATION_GUIDE.md)  
Pricing & Free Tier reference: [https://ai.google.dev/gemini-api/docs/pricing](https://ai.google.dev/gemini-api/docs/pricing)

1. Sign in to **Google AI Studio** ([https://aistudio.google.com/](https://aistudio.google.com/)) and create a Developer API key (`AIza...`) without linking paid Cloud Billing.
2. In **Settings -> AI Configuration -> Google Gemini**, paste your API key into the write-only password field and click **Save Key** (encrypted at rest using **Windows DPAPI** under `ai.gemini.api_key`; removable via **Remove Key** or **Disconnect**).
3. Click **Connect Gemini** or **Test Connection** to authenticate via `x-goog-api-key` and dynamically discover current Free Tier models with context/output token limits and capability flags (no unlimited free usage guarantee; RPM/TPM/RPD limits apply).
4. Configure independent **Connection Timeout (s)**, **Inference Timeout (s)**, **Default Temperature**, **Max Output Tokens**, and **Stream responses by default**, click **Save Gemini Configuration**, or click **Set Google Gemini Default**.

---

## 4. Groq Setup (Free Tier)

Official documentation: [https://console.groq.com/docs/overview](https://console.groq.com/docs/overview)

1. Sign in to **Groq Console** ([https://console.groq.com/](https://console.groq.com/)) and generate an API key (`gsk_...`) without enabling paid billing.
2. In **Settings -> AI Configuration**, expand **Groq -> Configure**, paste your `gsk_...` key, and click **Save Key** (DPAPI-encrypted under `ai.groq.api_key`).
3. Click **Test Connection** to query `GET https://api.groq.com/openai/v1/models` and load eligible chat models (such as `openai/gpt-oss-20b` or other currently active models returned by your account; deprecated or audio/TTS endpoints like `whisper-*` are automatically excluded or replaced on connect).
4. **Rate Limits**: Groq enforces organization-level **RPM**, **RPD**, **TPM** (commonly ~8,000 TPM on standard free endpoints), and **TPD** caps visible under *Settings -> Limits* in Groq Console. Exceeding limits returns `429 RATE_LIMIT_EXCEEDED` or `FREE_QUOTA_EXHAUSTED` cleanly.

---

## 5. OpenRouter Setup (Free Models Only)

Official documentation: [https://openrouter.ai/docs/quickstart](https://openrouter.ai/docs/quickstart)

1. Create an OpenRouter account at [https://openrouter.ai/](https://openrouter.ai/) and create an API key (`sk-or-v1-...`) without adding prepaid credits.
2. In **Settings -> AI Configuration**, expand **OpenRouter -> Configure**, paste your `sk-or-v1-...` key, and click **Save Key** (DPAPI-encrypted under `ai.openrouter.api_key`).
3. Click **Test Connection** to query `GET https://openrouter.ai/api/v1/models`.
4. **Strict `$0` Model Filtering**:
   - Only `openrouter/free` (OpenRouter's zero-cost auto router) and `:free` models whose `pricing.prompt`, `pricing.completion`, and `pricing.request` metadata all equal `0` are selectable.
   - Paid pay-as-you-go models (e.g., `openai/gpt-4o`, `anthropic/claude-3.5-sonnet`) are automatically hidden and hard-blocked with `403 PAID_PROVIDER_BLOCKED`.
   - OpenRouter applies free-tier per-minute (`~20 RPM`) and daily (`~50 RPD`) rate limits on zero-balance accounts.

---

## 6. Switching Providers, Timeouts, Disconnect & Cloud Fallback

- **Manual Provider Switching**: Switch active default providers in **Settings -> AI Configuration** (`Set <Provider> Default`) or switch directly inside the **Assistant** workspace header selector (`PUT /api/v1/ai/configuration`).
- **Per-Provider Timeouts**: Each provider card allows configuring an isolated `1–600s` request timeout via `timeout_seconds` (`PATCH /api/v1/ai/providers/{id}`).
- **Last Connected vs. Errors**: Provider cards show real `last_connected_at`, `last_error`, `connection_message`, and `authentication` state without faking `CONNECTED`.
- **Disconnect (`POST /api/v1/ai/providers/{id}/disconnect`)**: Disconnecting a cloud provider clears its live connection status **and deletes the encrypted API key from the DPAPI vault** cleanly.
- **Explicit Cloud Fallback**: Disabled by default (`cloud_fallback_enabled=false`). Only when you explicitly enable cloud providers, select a configured free-tier cloud provider (`gemini`, `groq`, or `openrouter`), and confirm the **Approve Cloud Fallback** dialog will connectivity failures on default local Ollama fall back to that approved provider.

---

## 7. Security & Privacy Boundaries

- Cloud API keys are **never** stored in SQLite (`ai_provider_configs` or `app_settings`), environment `.env` commits, React state/storage, diagnostics JSON exports, error payloads, or logs (`AIza*`, `gsk_*`, `sk-*` prefixes are redacted automatically).
- All cloud prompts travel over HTTPS to the selected vendor (`Google`, `Groq`, or `OpenRouter`); choose **Ollama** whenever strict on-device prompt privacy is required.
