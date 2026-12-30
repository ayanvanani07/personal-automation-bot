# Live External Integration Testing Guide (Gmail, Google Calendar, GitHub)

## Important Truthfulness Boundary

In environments without live OAuth 2.0 application credentials and dedicated test accounts, automated CI runs deterministic `httpx2.MockTransport` HTTP simulations plus real SQLite OAuth state persistence and Windows DPAPI encryption tests. Mocked tests verify internal security logic, state persistence, replay blocking, and tool authorization, **not live external Google/GitHub API endpoints**. Live verification requires executing this checklist using dedicated non-production test accounts.

---

## 1. Prerequisites (Dedicated Test Accounts Only)

Configure environment variables strictly for your test OAuth applications (never embed production secrets in builds or repositories):

- **Google (Gmail & Calendar)** (`http://127.0.0.1:8000/api/v1/integrations/oauth/gmail/callback` and `.../google_calendar/callback`, or HTTPS redirect in production):
  - `GOOGLE_OAUTH_CLIENT_ID`
  - `GOOGLE_OAUTH_CLIENT_SECRET`
- **GitHub OAuth App** (`http://127.0.0.1:8000/api/v1/integrations/oauth/github/callback` or HTTPS redirect):
  - `GITHUB_OAUTH_CLIENT_ID`
  - `GITHUB_OAUTH_CLIENT_SECRET`

Use dedicated disposable/sandbox accounts and test repositories (`test-repo` private sandbox), never personal inbox, primary work calendar, or production repositories.

---

## 2. Gmail Live Checklist

1. Connect via **Integrations -> Gmail -> Connect Account** (`S256` PKCE + CSRF state saved in SQLite `oauth_pending_states`).
2. Verify callback succeeds cleanly and replay of the exact same callback `state` returns HTTP `409 OAUTH_STATE_REPLAYED`.
3. Restart app cleanly; confirm connection status remains `CONNECTED` and encrypted tokens reload via DPAPI.
4. Test read operations: list messages, search messages, read message body/thread metadata, list labels.
5. Test management/drafts: mark read/unread, archive/unarchive, add/remove label, create draft reply.
6. Test sending (`gmail_send_message`): confirm explicit single-use **Approval Center** confirmation is required before transmission, and `idempotency_key` blocks duplicate resends even after restart.

---

## 3. Google Calendar Live Checklist

1. Connect test Google account under **Integrations -> Google Calendar**.
2. List calendars, list/search events on dedicated test calendar, and run free-time search.
3. Submit event creation/update/delete through Assistant or Integrations -> confirm approval dialog gating and verify changes in test calendar.

---

## 4. GitHub Live Checklist

1. Connect dedicated test GitHub account under **Integrations -> GitHub**.
2. List repositories, branches, commits, open issues, and pull request details (read-only).
3. Test approval-gated creation/comment on an issue in a dedicated sandbox test repository (never merge PRs or mutate production repositories).
4. Verify **Disconnect** revokes/deletes local vault credentials and confirm no OAuth tokens or client secrets appear anywhere in `app.log`, `electron-shell.log`, or **Export Diagnostics** JSON.
