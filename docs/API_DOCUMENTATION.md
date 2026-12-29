# API Documentation

Base URL (local development): `http://127.0.0.1:8000`  
API Prefix: `/api/v1`

Every HTTP response includes an `X-Request-ID` correlation header (propagated from the incoming `X-Request-ID` header if provided, or generated per request).

---

## Standard Error Format (`ErrorResponse`)

```json
{
  "error": "not_found",
  "message": "Task '00000000-0000-0000-0000-000000000000' was not found.",
  "details": {
    "resource": "Task",
    "identifier": "00000000-0000-0000-0000-000000000000"
  },
  "timestamp": "2026-12-30T02:15:00Z"
}
```

- `404 Not Found`: Missing resource (`error: "not_found"`)
- `409 Conflict`: Uniqueness/constraint conflict (`error: "conflict"` / `"database_conflict"`)
- `422 Unprocessable Content`: Validation or invalid state transition (`error: "validation_error"` / `"invalid_state_transition"`)
- `500 Internal Server Error`: Sanitized server/database failure without stack traces
- `503 Service Unavailable`: Health degraded when SQLite connectivity fails

---

## 1. Health & System Endpoints

### `GET /api/v1/health`

Returns `200 OK` when SQLite is reachable (`503` if disconnected):

```json
{
  "status": "ok",
  "service": "Personal Automation Bot",
  "version": "0.2.0",
  "environment": "development",
  "database": "connected",
  "timestamp": "2026-12-30T02:15:00Z"
}
```

### `GET /api/v1/system/status`

Returns non-sensitive runtime diagnostics (`service`, `version`, `environment`, `api_prefix`, `python_version`, `platform`, `database_dialect`, `database_connected`, `uptime_seconds`, `timestamp`).

---

## 2. Settings Endpoints

### `GET /api/v1/settings?limit=20&offset=0`

Returns paginated non-secret settings (`items`, `total`, `limit`, `offset`).

### `GET /api/v1/settings/{key}`

Returns a single setting or `404 Not Found`.

### `PUT /api/v1/settings/{key}`

Creates or updates a typed setting. Rejects credential-like keys (`*api_key*`, `*token*`, `*secret*`, `*password*`) and invalid typed values with `422`.

Request:
```json
{
  "value": "compact",
  "value_type": "string",
  "description": "UI layout density"
}
```

Response (`200 OK`):
```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "key": "ui.density",
  "value": "compact",
  "value_type": "string",
  "description": "UI layout density",
  "created_at": "2026-12-30T02:15:00Z",
  "updated_at": "2026-12-30T02:15:00Z"
}
```

### `GET /api/v1/settings/credentials`

Lists encrypted credential keys with masked previews (`[{"key": "github.pat", "masked_preview": "••••••••"}]`). Plaintext secrets are never returned.

### `PUT /api/v1/settings/credentials/{key}`

Encrypts and stores a write-only credential via Windows DPAPI (`{"value": "..."}`).

### `DELETE /api/v1/settings/credentials/{key}` (`204 No Content`)

Deletes a stored credential or returns `404`.

---

## 3. Conversation Endpoints

### `POST /api/v1/conversations` (`201 Created`)

Request:
```json
{
  "title": "Morning Ops Review"
}
```

### `GET /api/v1/conversations?status=active&limit=20&offset=0`

Lists conversations ordered by `updated_at DESC`, with optional `status` filter (`active` | `archived`).

### `GET /api/v1/conversations/{conversation_id}`

Returns conversation metadata or `404`.

### `PATCH /api/v1/conversations/{conversation_id}`

Updates `title` and/or `status`.

### `GET /api/v1/conversations/{conversation_id}/messages?limit=20&offset=0`

Returns paginated messages for the conversation in chronological order (`created_at ASC`).

---

## 4. Task Endpoints

### `POST /api/v1/tasks` (`201 Created`)

Creates a persistent task with optional ordered steps (execution deferred to Phase 4).

Request:
```json
{
  "title": "Inspect System Logs",
  "description": "Collect diagnostic details",
  "conversation_id": null,
  "priority": 3,
  "steps": [
    { "sequence": 1, "name": "Locate log directory" },
    { "sequence": 2, "name": "Read latest entries" }
  ]
}
```

### `GET /api/v1/tasks?status=pending&limit=20&offset=0`

Returns paginated task summaries with optional `status` and `conversation_id` filters.

### `GET /api/v1/tasks/{task_id}`

Returns task metadata along with its ordered `steps`, or `404` if missing.

---

## 5. Approval Endpoints

- `GET /api/v1/approvals?status=pending&limit=20&offset=0`: Lists approval requests.
- `POST /api/v1/approvals` (`201 Created`): Creates a pending approval snapshot (`task_id`, `action_type`, `target`, `parameters_snapshot`).
- `GET /api/v1/approvals/{approval_id}`: Retrieves an approval record (`404` if missing).
- `POST /api/v1/approvals/{approval_id}/approve`: Approves a pending request and emits `approval.decided`.
- `POST /api/v1/approvals/{approval_id}/reject`: Rejects a pending request with optional `{"reason": "..."}` and emits `approval.decided`.

---

## 6. Tool Registry & Execution Endpoints

- `GET /api/v1/tools?limit=20&offset=0`: Lists all registered tools merged with database `enabled` flags and `default_risk` metadata.
- `GET /api/v1/tools/{tool_name}`: Retrieves tool metadata and JSON parameter schema.
- `PATCH /api/v1/tools/{tool_name}`: Enables/disables a tool or updates its stored configuration (`{"enabled": false}`).
- `POST /api/v1/tools/{tool_name}/execute`: Evaluates `PermissionManager` (`RiskClassifier` + `PolicyEngine` + `ApprovalManager`). Returns:
  - `{"status": "executed", "result": {...}}` when permitted (or supplied with matching `approval_id`).
  - `{"status": "awaiting_approval", "approval_id": "..."}` when high/critical risk requires user approval.
  - `403 Forbidden` when denied by policy or tool disablement.

---

## 7. Audit Log & WebSocket Endpoints

- `GET /api/v1/logs?level=INFO&limit=30&offset=0`: Lists sanitized `ExecutionLog` entries newest-first.
- `WS /ws`: Emits `connected`, `pong` (on `"ping"`), `approval.requested`, `approval.decided`, `tool.executed`, `tool.updated`, and `setting.updated` JSON events.

