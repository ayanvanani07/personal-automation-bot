# Google Gemini Integration Guide (Phase 15.2.2)

Personal Automation Bot integrates **Google Gemini** (`gemini`) as an optional, free-tier cloud AI provider via the unified `AIProvider`, `AIProviderManager`, and `AIOrchestrator` architecture—alongside primary local **Ollama**.

> **Zero-Cost Policy & Free-Tier Limits Notice**: Google Gemini Free Tier usage via Google AI Studio requires no payment card or billing account, **but free-tier access is not unlimited**. Requests are subject to model-specific **RPM** (Requests Per Minute), **TPM** (Tokens Per Minute), and **RPD** (Requests Per Day) limits enforced by Google. Prompts sent to Google Gemini travel over HTTPS to Google servers and may be subject to Google AI Studio Free Tier data usage policies. Paid-tier models (`pro`, `ultra`, `neon`, `carbon`, `imagen`, `veo`, `embedding`, audio/live endpoints) remain blocked (`403 PAID_PROVIDER_BLOCKED`), and quota exhaustion fails closed rather than silently enabling paid billing.

---

## 1. Creating a Google AI Studio Free-Tier API Key

Official documentation: [https://ai.google.dev/gemini-api/docs](https://ai.google.dev/gemini-api/docs)

1. Sign in to **Google AI Studio** ([https://aistudio.google.com/](https://aistudio.google.com/)).
2. Create an API key (`AIza...`) in a Free Tier project without linking paid Cloud Billing.
3. **Never** commit your API key to Git, paste it into `.env` files tracked in source control, or include it in logs or screenshots.

---

## 2. Configuring Google Gemini in Personal Automation Bot

Open **Settings -> AI Configuration -> Google Gemini**:

1. **Save Encrypted API Key**:
   - Paste your key into the write-only **Google AI Studio API key** password input and click **Save Key** (or **Replace Key**).
   - The key is encrypted immediately via **Windows DPAPI** (`CredentialManager`) under key `ai.gemini.api_key` inside `storage/credentials.vault`.
   - API keys are **never** stored in SQLite (`ai_provider_configs` or `app_settings`), returned in API payloads, stored in Electron renderer storage, or printed in execution/audit logs or diagnostic bundles.
2. **Connect & Discover Live Models**:
   - Click **Connect Gemini** (`POST /api/v1/ai/providers/gemini/connect`) or **Test Connection** (`POST /api/v1/ai/providers/gemini/test-connection`).
   - Backend queries Google Gemini `GET /v1beta/models` (following `nextPageToken` pagination) using header authentication (`x-goog-api-key`)—never passing API keys in URL query strings.
   - Connection status reports `CONNECTED` only when a real upstream check succeeds, updating `last_connected_at` and discovered models cleanly.
3. **Independent Runtime Settings (`PATCH /api/v1/ai/providers/gemini`)**:
   - **Connection Timeout (s)** (`connect_timeout_seconds`, `1–60`s, default `10`s)
   - **Inference Timeout (s)** (`timeout_seconds`, `1–600`s, default `60`s)
   - **Default Temperature** (`temperature`, `0.0–2.0`)
   - **Max Output Tokens** (`max_tokens`, optional `1–32768`, mapped to Gemini `generationConfig.maxOutputTokens`)
   - **Stream Gemini responses by default** (`stream_by_default`)
   - Saving Gemini configuration never alters Ollama's independent timeouts, URL, or model selection.
4. **Remove Key or Disconnect**:
   - **Remove Key** (`PATCH /api/v1/ai/providers/gemini` with `{"clear_api_key": true}`) or **Disconnect** (`POST /api/v1/ai/providers/gemini/disconnect`) deletes the DPAPI credential cleanly and resets status to `UNCONFIGURED`.

---

## 3. Dynamic Model Discovery, Selection & Deprecation Handling

- Personal Automation Bot **does not hardcode a stale default model ID** for Gemini. Instead, `/connect` and **Refresh Models** inspect live models supporting `generateContent` from `GET /v1beta/models` (for example current Flash, Flash-Lite, or Hydrogen releases such as `gemini-3-flash-preview`, `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-4-hydrogen`, or `gemini-2.5-flash` depending on your AI Studio project access).
- Each discovered model entry displays input/output token limits and capability flags (`Streaming`, `JSON Schema`).
- **Deprecated / Unavailable Selection Warning**: Legacy `gemini-1.0` / `gemini-1.5` or sunsetted models return `422 MODEL_NOT_AVAILABLE` (`selected_model_available: false`) with UI guidance prompting you to click **Refresh Models** and choose a supported Free Tier model.
- **Zero-Cost Model Enforcement**: Frontier/paid-only tiers (`pro`, `ultra`, `neon`, `carbon`, `imagen`, `veo`, media/audio/live/embedding models) are filtered out during discovery and hard-blocked with `403 PAID_PROVIDER_BLOCKED`.

---

## 4. Provider Switching, Assistant & AI Orchestration Boundaries

- Switch manually between **Ollama** and **Google Gemini** inside **Settings -> AI Configuration** (`Set Google Gemini Default`) or from the **Assistant** workspace selector while preserving conversation history.
- **No Silent Fallback or Cloud Leak**: When Gemini is unconfigured, failing, or quota-exhausted (`429 FREE_QUOTA_EXHAUSTED`), requests fail closed without silently switching to paid billing or falling back behind the user's back. Likewise, local Ollama requests never silently route to Gemini unless explicit opt-in cloud fallback (`cloud_fallback_enabled=true`) has been approved by the user.
- **Strict Security Separation**:
  `User Request -> GeminiProvider -> Structured Plan -> PlanValidator -> PermissionManager -> ApprovalManager -> AutomationEngine`
  Gemini responses cannot execute shell commands, bypass `ToolRegistry`, approve their own actions, or skip confirmation policies.

---

## 5. Troubleshooting

| Symptom / Error Code | Cause | Resolution |
| --- | --- | --- |
| `401 AUTHENTICATION_FAILED` | Invalid, expired, or revoked `AIza...` API key | Replace your Google AI Studio API key in **Settings -> AI Configuration -> Google Gemini** and click **Connect Gemini**. |
| `429 RATE_LIMIT_EXCEEDED` | Temporary per-minute RPM/TPM limit exceeded | Wait briefly and retry, increase inference timeout if needed, or switch manually to local Ollama. |
| `429 FREE_QUOTA_EXHAUSTED` | Daily Free Tier RPD/project quota reached | Wait for Google AI Studio quota reset or switch manually to local Ollama. No automatic paid fallback occurs. |
| `403 PAID_PROVIDER_BLOCKED` | Attempted to use a paid-only model (`pro`, `ultra`, etc.) | Select a verified Free Tier model discovered under **Refresh Models**. |
| `422 MODEL_NOT_AVAILABLE` | Selected model was deprecated, unsupported for `generateContent`, or safety-blocked | Click **Refresh Models** and choose a current supported model, or rephrase benign prompts if safety-blocked. |
| `504 REQUEST_TIMEOUT` / `503 CONNECTION_FAILED` | Network drop, connect timeout, or mid-stream interruption | Check internet access/firewall to `https://generativelanguage.googleapis.com` and tune timeouts in Gemini Configuration. |
