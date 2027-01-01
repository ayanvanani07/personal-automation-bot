# Ollama Local AI Integration Guide (Phase 15.2.1)

Personal Automation Bot uses **Ollama** as its primary, recommended, zero-cost **local AI inference** provider (`FREE_LOCAL`). Prompts and conversation context stay on your Windows 11 machine (`http://127.0.0.1:11434`), requiring **$0 API fees**, no subscriptions, and no payment cards.

> **Important Resource Note**: While Ollama inference costs \$0 in external API charges, local inference uses CPU/RAM/GPU resources, electricity, and disk space for downloaded model weights.

---

## 1. Windows 11 Installation & Verification

1. Download the official Windows installer from [https://ollama.com/download/windows](https://ollama.com/download/windows).
2. Run the installer and accept the standard installation path (`%LOCALAPPDATA%\Programs\Ollama\ollama.exe`).
3. Open **PowerShell** and verify Ollama is installed:
   ```powershell
   ollama --version
   ```
4. Start the local Ollama daemon (if not already running in the system tray):
   ```powershell
   ollama serve
   ```
5. Verify the API server is listening on the default loopback endpoint:
   ```powershell
   Invoke-RestMethod http://127.0.0.1:11434/api/version
   ```

---

## 2. Installing Recommended Models

Pull models either directly from **Settings -> AI Configuration -> Ollama Local Model Manager** (with explicit confirmation, progress bar, and safe cancellation) or via PowerShell:

| System RAM | Recommended Model | Approximate Size | Command |
| --- | --- | --- | --- |
| `< 8 GB` RAM | `qwen2.5:1.5b` or `llama3.2:1b` | ~1.0–1.3 GB | `ollama pull qwen2.5:1.5b` |
| `8–15 GB` RAM | `llama3.2:3b` | ~2.0 GB | `ollama pull llama3.2:3b` |
| `>= 16 GB` RAM | `qwen2.5:7b` or `llama3.1:8b` | ~4.7–4.9 GB | `ollama pull llama3.1:8b` |

- Verify installed models locally with `ollama list`.
- **Zero-Cost Local Tag Enforcement**: Remote `:cloud` proxy tags (for example `model:cloud`) are rejected with `403 PAID_PROVIDER_BLOCKED`.

---

## 3. Connecting & Configuring Ollama in Personal Automation Bot

Open **Settings -> AI Configuration -> Ollama**:

1. **Connect / Test Connection**:
   - Click **Connect** (`POST /api/v1/ai/providers/ollama/connect`) or **Test Connection** (`POST /api/v1/ai/providers/ollama/test-connection`).
   - Backend checks whether the Ollama binary is present (`ollama` on `PATH` or `%LOCALAPPDATA%\Programs\Ollama\ollama.exe`) and probes `/api/tags` and `/api/version` at the configured loopback URL.
   - Connection state stays strictly honest: if the daemon is offline or Ollama is not installed, status reports `DISCONNECTED` with actionable guidance—never `CONNECTED`.
2. **Server & Inference Settings (`PATCH /api/v1/ai/providers/ollama`)**:
   - **Ollama Server URL** (`base_url`): Defaults to `http://127.0.0.1:11434`. Restricted by SSRF validation to loopback HTTP hosts only (`127.0.0.1`, `localhost`, `::1`, or `127.0.0.0/8`).
   - **Connection Timeout (s)** (`connect_timeout_seconds`): Defaults to `10` seconds.
   - **Inference Timeout (s)** (`timeout_seconds`): Defaults to `60` seconds (`1–600`).
   - **Temperature** (`temperature`): Sampling temperature default (`0.0–2.0`).
   - **Max Output Tokens** (`max_tokens`): Optional generation cap passed to Ollama `options.num_predict`.
   - **Streaming Enabled by Default** (`stream_by_default`): Enables live token streaming in provider test inference and Assistant chats.
3. **Model Discovery, Download, Selection & Deletion**:
   - Installed models show exact model names, parameter sizes/quantization metadata, and formatted disk sizes.
   - Missing configured models are flagged transparently (`selected_model_available: false`) without crashing or inventing model entries.
   - **Download Model**: Requires explicit confirmation in the UI (`confirm_download: true` on `POST /api/v1/ai/providers/ollama/models/pull/start`), streams progress over `ai.model_pull_progress` WebSocket events and pollable `GET /api/v1/ai/providers/ollama/models/pull/{pull_id}`, and can be safely aborted anytime via **Cancel Download** (`POST /api/v1/ai/providers/ollama/models/pull/{pull_id}/cancel`).
   - **Delete Model**: Click **Delete** and confirm inside the explicit deletion dialog (`DELETE /api/v1/ai/providers/ollama/models` / `POST .../models/delete`). Automatic deletion is never performed.
4. **Provider Test & Cancellation**:
   - Use **Run Provider Test** to test streaming text or JSON inference (`POST /api/v1/ai/generate/stream` or `/api/v1/ai/generate`), inspect latency and active model metadata, or abort an in-flight inference request via **Cancel Request** (`AbortController`).

---

## 4. Security & Privacy Architecture

1. **Loopback-Only SSRF Guard (`validate_ollama_base_url`)**:
   - Rejects remote hosts, cloud metadata endpoints (`169.254.169.254`), private LAN IPs (`192.168.x.x`, `10.x.x.x`), embedded userinfo credentials, query parameters, non-empty URL paths, and proxy environment hijacking (`trust_env=False`).
2. **Response & Stream Size Caps**:
   - Single JSON responses from Ollama are bounded by `OLLAMA_MAX_RESPONSE_BYTES` (2 MB); streaming outputs are bounded by `OLLAMA_MAX_STREAM_CHARS` (1,000,000 chars) to prevent memory exhaustion.
3. **No Silent Cloud Fallback**:
   - When Ollama is offline or unavailable, requests fail closed cleanly with `CONNECTION_FAILED` or `PROVIDER_UNAVAILABLE`. Personal Automation Bot never switches to Gemini, Groq, OpenRouter, or any paid service automatically without explicit user configuration and approval (`cloud_fallback_enabled=true`).
4. **Authorization Separation & Audit Privacy**:
   - Every Ollama response inside `AIOrchestrator` must pass `PlanValidator`, `RiskClassifier`, `PolicyEngine`, and single-use `ApprovalManager` gates before `AutomationEngine` can execute any tool.
   - Audit logs record provider actions (`ai.provider.connected`, `ai.model.pulled`, `ai.model.deleted`, `ai.provider.disconnected`, generation status/duration) **without logging raw user prompts or raw model responses**.

---

## 5. Troubleshooting

| Symptom / Error Code | Cause | Resolution |
| --- | --- | --- |
| `CONNECTION_FAILED` + `"Ollama is not installed on this Windows host"` | `ollama.exe` was not found and port `11434` is unreachable | Install from [https://ollama.com/download/windows](https://ollama.com/download/windows), launch Ollama, then click **Connect**. |
| `CONNECTION_FAILED` + `"Ensure Ollama is running ('ollama serve')"` | Ollama is installed, but daemon is stopped or listening on another local port | Start `ollama serve` or verify **Ollama Server URL** (`http://127.0.0.1:11434`). |
| `422` Validation error saving Ollama URL | URL uses a non-loopback host, HTTPS/non-HTTP scheme, path, query, or embedded credentials | Use loopback HTTP URLs such as `http://127.0.0.1:11434` or `http://localhost:11434`. |
| `MODEL_NOT_FOUND` (`selected_model_available: false`) | Configured model was removed or not yet pulled | Select an installed model or pull a model from **Ollama Local Model Manager**. |
| `FREE_QUOTA_EXHAUSTED` / `"Insufficient local system memory"` | Selected model exceeds available host RAM/VRAM | Switch to a smaller quantized model such as `qwen2.5:1.5b` or `llama3.2:1b`. |
| `REQUEST_TIMEOUT` | Cold model load or large prompt exceeded timeout | Increase **Inference Timeout (s)** (e.g., `120`s) or **Connection Timeout (s)** in Settings and save configuration. |
