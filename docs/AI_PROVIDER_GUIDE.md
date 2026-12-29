# AI Provider Guide (Zero-Cost Policy)

Personal Automation Bot enforces a strict **Zero-Cost AI Policy**: every default and optional AI workflow is designed to work without mandatory API credits, prepaid balances, subscriptions, or payment cards.

---

## 1. Strict Zero-Cost Policy

- **Primary provider**: **Ollama (local inference)** is enabled and selected by default (`FREE_LOCAL`). It requires **no API key, no account, and no cloud billing**.
- **Optional cloud provider**: **Google Gemini Free Tier** (`FREE_CLOUD_LIMITED`) is strictly optional and restricted to verified Free Tier models (e.g., `gemini-2.5-flash`, `gemini-2.5-flash-lite`, `gemini-2.0-flash`, `gemini-2.0-flash-lite`).
- **Hard-blocked categories**: Providers classified as `PAID`, `TRIAL_ONLY`, or `UNKNOWN`, as well as paid-only Gemini models (such as `gemini-2.5-pro`, `ultra`, `imagen`, `veo`), are blocked in backend code (`403 PAID_PROVIDER_BLOCKED`).
- **No silent paid or cloud fallback**: If Gemini exhausts its free-tier quota (`FREE_QUOTA_EXHAUSTED`), or if Ollama is unreachable (`CONNECTION_FAILED`), the application stops the request, informs you, and lets you decide manually how to proceed.

> **Important Note on Local Cost**: Local Ollama inference incurs **\$0 in API usage charges**, but still uses your computer's CPU/RAM/GPU resources, electricity, and disk space for downloaded model weights.

---

## 2. Ollama Setup (Primary Local AI)

Official documentation: [https://docs.ollama.com/](https://docs.ollama.com/)

### Installation on Windows 11
1. Download and install Ollama for Windows from [https://ollama.com/download](https://ollama.com/download).
2. Verify the local daemon is running on the default port:
   ```powershell
   ollama serve
   ```
   By default Personal Automation Bot connects to `http://localhost:11434`.

### Installing Local Models (Explicit Consent)
Personal Automation Bot **never downloads large model weights automatically**. You can install a model in two explicit ways:
- From a Windows terminal:
  ```powershell
  ollama pull llama3.2:1b
  ```
- From **Settings -> AI Providers & Models -> Ollama Configuration**, inspect the hardware recommendation cards, choose or enter a local model tag, and confirm the explicit consent dialog (**Confirm Download**).

> Remote cloud-proxied Ollama tags (such as `*:cloud`) are blocked under the local-only policy.

### Hardware-Based Model Recommendations
No dedicated GPU or high VRAM is assumed. The backend reads your host RAM, CPU logical core count, and available storage via `psutil` to recommend conservative quantized models:

| System RAM | Recommended Models | Approx. Download | Notes |
| --- | --- | --- | --- |
| `< 8 GB` RAM | `qwen2.5:1.5b`, `llama3.2:1b` | ~1.0–1.3 GB | Fast CPU-friendly footprints |
| `8–15 GB` RAM | `llama3.2:3b` | ~2.0 GB | Balanced desktop quality |
| `>= 16 GB` RAM | `qwen2.5:7b`, `llama3.1:8b` | ~4.7–4.9 GB | Higher reasoning and JSON accuracy |

---

## 3. Google Gemini Free Tier Setup (Optional Cloud)

Official documentation: [https://ai.google.dev/gemini-api/docs](https://ai.google.dev/gemini-api/docs)  
Pricing & Free Tier reference: [https://ai.google.dev/gemini-api/docs/pricing](https://ai.google.dev/gemini-api/docs/pricing)

### Generating a Free-Tier API Key
1. Sign in to Google AI Studio and create a Developer API key **without linking a paid Cloud Billing account**.
2. Open **Settings -> Google Gemini Configuration**, paste the API key into the password field, and click **Save Key**.
3. The backend encrypts the key using **Windows DPAPI** (`CryptProtectData`) under `ai.gemini.api_key` in `storage/credentials.vault`. The key is never stored in SQLite, `AppSetting`, frontend `localStorage`, or returned by any API endpoint.
4. Click **Test Connection** to verify connectivity and load currently eligible Free Tier models.

### Free-Tier Limitations & Quotas
- Google Gemini's Free Tier enforces concurrent **RPM** (requests per minute), **TPM** (tokens per minute), and **RPD** (requests per day) limits.
- Free-tier model availability, rate limits, and data terms are controlled upstream by Google and may change over time. Check Google's pricing page for current eligibility.
- Under Google AI Studio's Free Tier terms, prompts/responses sent to Gemini may be processed under free-tier product-improvement terms—do **not** assume cloud prompts stay private on-device.

---

## 4. Provider & Model Selection

From **Settings**:
1. Test connectivity for Ollama and/or Gemini (`Test Connection`). A provider stays `UNKNOWN` or `UNCONFIGURED` until a real probe succeeds.
2. Select an installed Ollama model or a verified free-tier Gemini model from its dropdown.
3. Click **Select Ollama** or **Select Gemini** to activate it (`PUT /api/v1/ai/configuration`).
4. Use the **Provider Connection Inference Test** panel to verify unary or streaming responses (and optional strict JSON mode) through the unified abstraction.

---

## 5. Privacy Comparison: Local vs. Cloud

| Aspect | Ollama (Local AI) | Google Gemini (Free Cloud) |
| --- | --- | --- |
| Where prompts are processed | 100% on your Windows machine | Google Gemini API servers over HTTPS |
| Internet required at runtime | No (only when pulling new models) | Yes |
| API key / account required | No | Yes (Google AI Studio API key) |
| Usage quotas | Limited only by local hardware | Google RPM / TPM / RPD limits |

---

## 6. Connection Troubleshooting

- **`CONNECTION_FAILED` on Ollama**: Ensure Ollama is running (`ollama serve`) and reachable at `http://localhost:11434`, or update the saved URL in Settings if using a custom local port.
- **`MODEL_NOT_FOUND` on Ollama**: Install the selected model tag (`ollama pull <model>`) and click **Refresh Models**.
- **`MODEL_NOT_AVAILABLE` (out of memory)**: Switch to a smaller quantized model (e.g., `llama3.2:1b` or `qwen2.5:1.5b`).
- **`AUTHENTICATION_FAILED` on Gemini**: Re-enter a valid AI Studio Free Tier key and click **Replace Key** -> **Test Connection**.
- **`FREE_QUOTA_EXHAUSTED` on Gemini**: Daily/free quota was reached. Use the one-click **Switch to Local Ollama** prompt or wait for upstream quota reset.
- **`PAID_PROVIDER_BLOCKED`**: You attempted to select a paid-only model (e.g., `gemini-2.5-pro`), a `:cloud` Ollama tag, or a non-free provider blocked by the zero-cost policy.
