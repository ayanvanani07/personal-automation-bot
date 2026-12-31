# User Guide — Personal Automation Bot

## 1. Getting Started

After installing and launching Personal Automation Bot on Windows:

1. Check the status badge in the top bar: **Connected** confirms the embedded local FastAPI backend and SQLite database initialized cleanly.
2. Open **Settings -> AI Configuration** to manage all four supported AI backends (see [AI Provider Guide](AI_PROVIDER_GUIDE.md)):
   - **Ollama (Default — Local & Free)**: Run `ollama serve` locally and pull a model (for example `qwen2.5:3b` or `llama3.2:1b`). No API key or cloud account is required.
   - **Google Gemini, Groq, and OpenRouter (Optional Free Tiers)**: Store an optional API key (DPAPI-encrypted on Windows, never placed in SQLite), click **Test Connection**, pick an eligible free model (`openrouter/free` / `:free` on OpenRouter), tune per-provider timeouts (`1–600s`), or click **Disconnect** to remove stored credentials at any time.
   - **Manual Switching & Cloud Fallback**: Switch providers manually in **Settings -> AI Configuration** or directly from the **Assistant** workspace header. Cloud fallback remains disabled by default unless explicitly approved.

---

## 2. Workspaces

- **Dashboard (`Alt+1`)**: Live service health, execution metrics, quick launch shortcuts, and recent activity.
- **Assistant (`Alt+2`)**: Natural-language chat with conversation history, Markdown formatting, intent detection, and structured multi-step automation plan cards requiring approval before sensitive tool execution.
- **Desktop & Files (`Alt+3`)**: Discover Windows Start Menu apps, inspect visible windows, launch approved applications, monitor CPU/memory/disk resources, and inspect/organize files strictly within configured workspace roots.
- **Browser (`Alt+4`)**: Controlled Chromium browser automation sessions with strict SSRF protection, isolated non-persistent contexts, element locators, page inspection, screenshot captures, and approval-gated interactions.
- **Scheduler (`Alt+5`)**: Create timezone-aware one-time, interval, and cron workflows executed via `AutomationEngine`, inspect misfire/recovery history, and pause/resume schedules.
- **Integrations (`Alt+6`)**: Connect Gmail, Google Calendar, or GitHub accounts via OAuth 2.0, summarize unread mail, check calendar availability, and perform approval-gated external actions.
- **Memory (`Alt+7`)**: Inspect, approve, edit, expire, or permanently delete saved user preferences, project facts, and temporary context.
- **Intelligence (`Alt+8`)**: Review recurring workflow patterns, accept or dismiss recommendations, manage reusable workflows (including parameterized template runs), and rate executions.
- **Approvals (`Alt+9`)**: Review pending high-risk actions, inspect exact sanitized parameters, and approve once or reject.
- **Tools**: Browse registered automation tools, risk levels, schemas, and permission states.
- **History**: Inspect detailed execution logs, step outputs, tasks, and security audit trail.
- **Settings (`Alt+0`)**: Configure general preferences, AI providers, automation defaults, memory retention, Windows DPAPI credentials, runtime diagnostics, and SQLite backups/restores.

---

## 3. Backups, Diagnostics & Shortcuts

- Create a verified snapshot anytime in **Settings -> Application -> Create Backup**.
- Download a redacted JSON health report via **Settings -> Application -> Export Diagnostics** before filing an issue; API keys, tokens, passwords, and Windows user profile directory names are automatically stripped.
- Exported JSON reports normalize local Windows profile paths (`~`) and mask secrets automatically. For incident and database recovery procedures, see [Production Recovery Guide](PRODUCTION_RECOVERY_GUIDE.md).
- Global keyboard shortcuts:
  - `Ctrl+K`: Open Command Palette
  - `Ctrl+Shift+N`: Open Notification Center
  - `Alt+1` through `Alt+0`: Switch between primary workspaces
