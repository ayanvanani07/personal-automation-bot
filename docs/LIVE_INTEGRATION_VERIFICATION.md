# Live External Integration Verification Report & Procedure

*(Re-verified host preconditions on `2026-12-31`: `Ollama=disconnected (not installed/running on localhost:11434)`, `Gemini=unconfigured`, `Groq=unconfigured`, `OpenRouter=unconfigured`, `GoogleOAuth=False`, `GitHubOAuth=False`.)*

| Integration / Service | Audit Status | Host Precondition Observed |
| --- | --- | --- |
| **Google OAuth 2.0 (Gmail + Google Calendar)** | **BLOCKED** | `GOOGLE_OAUTH_CLIENT_ID` / `GOOGLE_OAUTH_CLIENT_SECRET` not configured in host environment; no live test Google account credentials present. |
| **GitHub OAuth 2.0 (GitHub REST API)** | **BLOCKED** | `GITHUB_OAUTH_CLIENT_ID` / `GITHUB_OAUTH_CLIENT_SECRET` not configured in host environment; no live test GitHub OAuth app/account attached. |
| **Ollama Local Inference** | **BLOCKED** | `ollama.exe` not installed (`LocalAppDataOllama=False`, `http://localhost:11434` unreachable on host). |
| **Google Gemini Free Tier** | **BLOCKED** | No live `AIza*` API key stored in workspace vault or environment. |
| **Groq Free Tier** | **BLOCKED** | No live `gsk_*` API key stored in workspace vault or environment. |
| **OpenRouter Free Models** | **BLOCKED** | No live `sk-or-v1-*` API key stored in workspace vault or environment. |

*(Note: Full mocked/offline protocol, OAuth CSRF/PKCE state persistence, DPAPI token storage, token refresh/revocation, idempotency guards, and multi-provider AI adapter + orchestration suites pass via Pytest; see `test_integrations_engine.py`, `test_phase10_integrations_api.py`, `test_ai_architecture.py`, `test_phase15_2_multi_provider_ai.py`, and `test_phase15_2_ai_api.py`.)*

---

## 1. Live Google OAuth (Gmail & Calendar) Verification Procedure

1. In Google Cloud Console (personal/sandbox GCP project without billing/paid workspace requirements), enable **Gmail API** and **Google Calendar API**, configure OAuth Consent Screen (*External -> Testing*), add your test Gmail address as a Test User, and create a Desktop/Web OAuth 2.0 Client with redirect URI:
   - `http://127.0.0.1:8000/api/v1/integrations/oauth/gmail/callback`
   - `http://127.0.0.1:8000/api/v1/integrations/oauth/google_calendar/callback`
2. Export credentials solely in backend runtime environment (`backend\.env` or OS user env, never committed):
   ```powershell
   $env:GOOGLE_OAUTH_CLIENT_ID = "<client-id>"
   $env:GOOGLE_OAUTH_CLIENT_SECRET = "<client-secret>"
   ```
3. Launch Personal Automation Bot, open **Integrations**, click **Connect Gmail** / **Connect Google Calendar**, authorize consent in browser, and verify:
   - Connection shows `connected` with masked metadata and zero plaintext token leakage in logs or API responses.
   - Restart the backend (`Settings -> Application -> Restart Backend`) and verify the connected account remains valid (loaded from Windows DPAPI vault).
   - Run read-only listing (unread emails, upcoming calendar events).
   - Attempt a draft/send or event creation and confirm `ApprovalDialog` triggers before upstream API dispatch.
   - Click **Disconnect** and confirm upstream revocation and vault key deletion succeed cleanly.

---

## 2. Live GitHub OAuth Verification Procedure

1. Create a GitHub OAuth App with callback URL `http://127.0.0.1:8000/api/v1/integrations/oauth/github/callback`.
2. Export `GITHUB_OAUTH_CLIENT_ID` and `GITHUB_OAUTH_CLIENT_SECRET`.
3. Connect account under **Integrations**, list repositories/issues (read-only), propose an issue creation on a throwaway sandbox repo and verify `ApprovalDialog` gating + `idempotency_key` duplicate prevention, then disconnect and revoke.

---

## 3. Live Ollama Local Inference Verification Procedure

1. Install Ollama for Windows (`https://ollama.com/download`), verify daemon responds at `http://127.0.0.1:11434/api/tags`, and pull a compact free local model (`ollama pull llama3.2:3b` or `qwen2.5:3b`).
2. Open **Settings -> AI Configuration**, click **Test Connection** on Ollama, select the installed model, then execute a natural-language instruction in **Assistant** (e.g., *"Check my system telemetry"*) and verify structured JSON planning + plan preview + execution end-to-end with zero cloud calls.

---

## 4. Live Cloud AI Providers (Gemini, Groq, OpenRouter) Verification Procedure

1. Open **Settings -> AI Configuration** in the desktop app.
2. For each provider you want to verify (**Google Gemini**, **Groq**, **OpenRouter**), expand **Configure**, paste your API key (`AIza...`, `gsk_...`, or `sk-or-v1-...`), and click **Save Key** (encrypted via Windows DPAPI; never share keys in plaintext files or chats).
3. Click **Test Connection** -> confirm `CONNECTED` status, note discovered model count (and on OpenRouter verify only `:free` / `openrouter/free` models appear), select a model, set the provider default, and run both a prompt in **Provider Connection Inference Test** (streaming + JSON) and a planning prompt in **Assistant**.
4. Optionally test **Disconnect** to confirm `has_api_key` flips back to `false` and the DPAPI vault entry is purged cleanly.
