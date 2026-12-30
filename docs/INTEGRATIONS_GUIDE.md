# Phase 10 — External Integrations & Connected Services Guide

Personal Automation Bot connects external services (**Gmail**, **Google Calendar**, and **GitHub**) through official REST APIs and OAuth 2.0 while strictly preserving Phase 3–9 security, encryption, single-use approvals, and `ToolRegistry` execution boundaries (`backend/app/integrations/`).

---

## 1. Architecture Overview

```text
OAuth 2.0 Start/Callback (backend/app/integrations/oauth_manager.py)
   ├── Single-use CSRF state + PKCE (S256) + origin & replay protection
   ├── Token bundle encrypted strictly in DPAPI CredentialManager vault
   └── Non-secret account & sync metadata stored in SQLite (integration_connections / integration_sync_states)

Service & Tool Layer (Gmail / Google Calendar / GitHub)
   ├── IntegrationManager.resolve_connection()  ──▶ Account ownership, scope, & token expiry checks
   ├── TokenManager                             ──▶ Auto-refresh expired tokens; mark revoked on invalid_grant
   ├── Bounded idempotent GET retry (Retry-After) & non-idempotent write deduplication
   └── Registered Tools -> PermissionManager -> ApprovalManager -> ToolRegistry.execute_authorized()
```

No external service integration bypasses `ToolRegistry.execute_authorized()`, and AI orchestration must plan steps that go through `AutomationEngine` and explicit user approval gates.

---

## 2. OAuth 2.0 & Environment Setup

OAuth client credentials are loaded exclusively from environment variables in `backend/app/core/config.py` (never hardcoded and never exposed to React):

| Service Family | Env Variables | Local Dev Callback URI |
| --- | --- | --- |
| **Google (Gmail & Calendar)** | `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | `http://127.0.0.1:8000/api/v1/integrations/oauth/gmail/callback` and `/google_calendar/callback` |
| **GitHub** | `GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET` | `http://127.0.0.1:8000/api/v1/integrations/oauth/github/callback` |

### Local Development Requirements
- Add both local backend callback URIs above to your Google Cloud OAuth 2.0 Web Client authorized redirect URIs and your GitHub OAuth App callback URL (`http://127.0.0.1:8000/api/v1/integrations/oauth/github/callback`).
- In production (`APP_ENV=production`), `validate_callback_redirect_uri()` enforces HTTPS callback URLs and rejects plain HTTP redirects.
- Requesting scopes outside `PROVIDER_SPECS[*].allowed_scopes` or returning broader unauthorized scopes is rejected with `403 INSUFFICIENT_SCOPES`.

### Requested Minimal Scopes
- **Gmail**: `userinfo.email`, `gmail.readonly`, `gmail.compose`, `gmail.modify`
- **Google Calendar**: `userinfo.email`, `calendar.readonly`, `calendar.events`
- **GitHub**: `read:user`, `user:email`, `repo`

---

## 3. Credential Storage & Multiple Accounts

- Multiple distinct accounts per provider are supported via unique `(provider, account_identifier)` rows in `integration_connections`.
- SQLite stores only `credential_ref` (`integration.<provider>.<connection_id>`), scopes, timestamps, and sync cursors.
- Actual `access_token` and `refresh_token` bundles live inside the centralized Windows DPAPI encrypted vault (`app.security.credential_manager.CredentialManager`) and are deleted immediately upon disconnect/revocation (`DELETE /api/v1/integrations/{provider}/connections/{id}`).
- No API endpoint, WebSocket frame, or `ExecutionLog` record ever emits plaintext tokens or client secrets.

---

## 4. Available Capabilities & Registered Tools (`ToolRegistry`)

### Gmail (11 tools)
- **LOW Risk (Allow)**: `gmail_list_messages`, `gmail_search_messages`, `gmail_get_message`, `gmail_get_thread`, `gmail_list_labels`
- **MEDIUM Risk (Allow)**: `gmail_create_draft`, `gmail_mark_read` (read/unread), `gmail_archive_message` (archive/star), `gmail_add_label`
- **HIGH Risk (`REQUIRE_APPROVAL`)**: `gmail_send_message` (supports To/CC/BCC, HTML/plain text, thread replies, and idempotency keys), `gmail_trash_message`

### Google Calendar (7 tools)
- **LOW Risk (Allow)**: `calendar_list_calendars`, `calendar_list_events`, `calendar_get_event`, `calendar_find_free_time`
- **HIGH Risk (`REQUIRE_APPROVAL`)**: `calendar_create_event` (validates IANA timezones, `end_time > start_time`, detects scheduling conflicts), `calendar_update_event`, `calendar_delete_event`

### GitHub (13 tools)
- **LOW Risk (Allow)**: `github_list_repositories`, `github_get_repository`, `github_list_branches`, `github_list_commits`, `github_list_issues`, `github_get_issue`, `github_list_pull_requests`, `github_get_pull_request` (with changed files metadata)
- **MEDIUM Risk (`REQUIRE_APPROVAL` — Confirmation Enforced)**: `github_create_issue`, `github_update_issue`, `github_add_issue_comment`, `github_create_pr_review`
- **CRITICAL Risk (`REQUIRE_APPROVAL`)**: `github_merge_pull_request`
- Repository deletion is explicitly **omitted and denied by policy**.

---

## 5. Prompt-Injection, Rate-Limit & Write-Reliability Protections

- Retrieved email subjects/bodies, calendar descriptions, GitHub issues/PRs, and commit messages are filtered with `neutralize_untrusted_text()`, bounded in size, and labeled `untrusted_source: true` with explicit prompt boundaries.
- Email headers (`To`, `Cc`, `Bcc`, `Subject`, `In-Reply-To`) strip `\r`/`\n` to prevent CRLF injection; GitHub slugs enforce strict `owner/repo` syntax.
- `IntegrationManager.request_api()` performs bounded retries (`INTEGRATION_MAX_RETRIES`, default `2`) honoring `Retry-After` strictly on idempotent `GET`/`HEAD` requests, never blindly retrying external `POST`/`PATCH`/`PUT`/`DELETE` mutations. Explicit `idempotency_key` / step keys prevent duplicate sends, events, or issues (`409 DUPLICATE_OPERATION_PREVENTED`).

---

## 6. API Endpoints & Desktop UI

- **API Prefix**: `/api/v1/integrations` (management, health probes, OAuth start/authorize/callback/revoke, Gmail, Google Calendar, and GitHub operations).
- **WebSocket Events**: `integration.connected`, `integration.disconnected`, `integration.connection_failed`, `integration.token_refreshed`, `integration.token_expired`, `integration.sync_started`, `integration.sync_completed`, `integration.sync_failed`, and `integration.health_updated`.
- **Desktop Workspace (`Integrations`)**: Monochrome cards for Gmail, Google Calendar, and GitHub displaying OAuth setup state, connected accounts, granted scopes, sync stream tables, registered tools, health probes, OAuth completion flow, reconnect controls, and disconnect confirmation dialogs.

---

## 7. Troubleshooting

- **`503 OAUTH_NOT_CONFIGURED`**: Ensure `GOOGLE_OAUTH_CLIENT_ID`/`GOOGLE_OAUTH_CLIENT_SECRET` or `GITHUB_OAUTH_CLIENT_ID`/`GITHUB_OAUTH_CLIENT_SECRET` are set in `backend/.env`.
- **`401 TOKEN_EXPIRED` / `TOKEN_REVOKED`**: Use **Reconnect** in the Integrations workspace to re-authorize via OAuth; DPAPI vault tokens rotate automatically on Google `refresh_token` grants until revoked.
- **`403 INSUFFICIENT_SCOPES` / `ACCOUNT_OWNERSHIP_MISMATCH`**: Reconnect with required least-privilege scopes or pass a matching `connection_id` for the target provider.
- **`429 RATE_LIMIT_EXCEEDED`**: Read requests automatically back off respecting `Retry-After`; inspect remaining quota on `GET /api/v1/integrations/github/health`.
