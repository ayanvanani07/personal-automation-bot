# Browser Automation Guide (Phase 8)

Phase 8 adds isolated Playwright Chromium automation routed strictly through Personal Automation Bot's centralized planning, permission, approval, execution, and audit pipeline.

---

## 1. Architecture (`backend/app/tools/browser/`)

All browser sessions and page interactions run on a dedicated asyncio reactor thread (`PlaywrightActorRuntime` in `browser_factory.py`) so FastAPI worker threads, Phase 6 `StepExecutor`, and concurrent API callers never hit greenlet thread-affinity failures.

| Module | Responsibility |
|---|---|
| `browser_manager.py` | Coordinates isolated sessions, navigation, inspection, interaction, screenshots, downloads, and shutdown cleanup |
| `browser_factory.py` | `PlaywrightActorRuntime` reactor thread and hardened non-privileged Chromium launcher with resolver/proxy lockdown |
| `browser_context.py` | `IsolatedBrowserContext` creating non-persistent contexts with multi-hop redirect & popup interception |
| `browser_firewall.py` | `ConnectionFirewallProxy` (in-process asyncio SOCKS5 firewall pinning single-resolution IPs at TCP `connect()` time) |
| `browser_security.py` | `BrowserSecurityService` enforcing protocol allowlists, literal & resolved IP firewalls, redirect checks, sensitive field/action classifiers |
| `browser_session.py` | `BrowserSession` and `ManagedPage` metadata/tab lifecycle tracking |
| `browser_registry.py` | Session capacity limits (`browser_max_sessions`), idle detection, disconnected checks, and SQLite `BrowserSessionRecord` persistence |
| `navigation.py` | Validated `navigate`, `go_back`, `go_forward`, and `reload` flows |
| `page_inspector.py` | Bounded visible text, heading, link, button, and form structure extraction marked with `untrusted_source=True` and `neutralize_untrusted_text()` |
| `element_locator.py` | Controlled locator resolution (`role`, `label`, `placeholder`, `text`, `testid`, `css`) enforcing visibility, enabled state, and ambiguity checks |
| `interaction.py` | `click`, `fill`, `select_option`, `set_checked`, `press_key`, and `scroll` with password blocking and approval gates |
| `screenshot_manager.py` | Confined `png`/`jpeg` captures saved under `storage/browser/screenshots/` |
| `download_manager.py` | Approval-gated downloads saved into `storage/browser/downloads/` with collision handling and executable blocking |
| `browser_storage.py` | Confined screenshot/download path allocation, filename sanitization, dangerous extension blocklist, and artifact lookup |
| `browser_events.py` | Sanitized `browser.*` WebSocket event publishing |
| `browser_tools.py` | 25 registered `ToolInterface` wrappers executed only via `ToolRegistry.execute_authorized()` |

---

## 2. Security & Privacy Controls

1. **SSRF, Private Network & Redirect Firewall**:
   - Permits `http://` and `https://` only; blocks `file://`, `javascript:`, `data:`, `chrome://`, `edge://`, `devtools://`, embedded URL credentials, alternative/obfuscated IP representations (integer, hex, octal, short IPv4, unwrapped IPv4-mapped IPv6), `localhost`, `.local`, `.internal`, loopback (`127.0.0.0/8`, `::1`), RFC 1918 private networks, CGNAT (`100.64.0.0/10`), and link-local/cloud metadata (`169.254.169.254`, `metadata.google.internal`, `fd00:ec2::254`, `100.100.100.200`).
   - Enforces **connection-time DNS-to-IP pinning** via `ConnectionFirewallProxy` (`socks5://127.0.0.1:<ephemeral>`) combined with `--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1` and `--proxy-bypass-list=<-loopback>`: Chromium delegates all hostname resolution and TCP dialing across pages, iframes, popups, XHR, fetch, and multi-hop redirects directly to Python's single-lookup validator before `asyncio.open_connection(validated_ip, port)`.
   - Tracks HTTP `3xx` `Location` headers across multi-hop redirect chains (`MAX_REDIRECT_HOPS=8`) via `IsolatedBrowserContext` and blocks redirect loops or restricted targets (`REDIRECT_BLOCKED`).
   - Optional local dev exceptions require explicit configuration via `BROWSER_ALLOWED_LOCAL_HOSTS` using canonical hostnames/loopback IPs (cloud metadata hosts remain unconditionally blocked).
2. **Isolated Non-Persistent Contexts & Headless Default**:
   - Launches isolated fresh contexts (`browser.new_context(...)`) — never attaches to or reads the user's personal Chromium profile, cookies, or saved credentials.
   - `BROWSER_DEFAULT_HEADLESS=true` and `BROWSER_ALLOW_VISIBLE_MODE=false` by default (`PolicyEngine` rejects visible-mode session creation unless explicitly enabled).
3. **Untrusted Webpage Data Boundary**:
   - `PageInspectorService` never exposes `<input type="hidden">`, password values, cookies, authorization headers, or unrestricted DOM dumps, and prohibits arbitrary AI-supplied `page.evaluate()` execution.
   - Extracted text, headings, and labels pass through `neutralize_untrusted_text()`, and responses set `untrusted_source: true` and `prompt_injection_boundary: "untrusted_web_content"`.
4. **Password Blocking & Submission/Download Approvals**:
   - `browser_fill` refuses `<input type="password">` and sensitive clues (`password`, `cvv`, `card_number`, `otp`, `ssn`, etc.).
   - `browser_click` (`submit=true` or submit/send/purchase/delete button clues), `browser_press_key` (`submit=true`), and `browser_download` are classified `HIGH` risk (`REQUIRE_APPROVAL`).
   - `BrowserStorageService` blocks dangerous executable/script extensions (`.exe`, `.bat`, `.ps1`, `.vbs`, `.js`, `.msi`, `.lnk`, `.dll`, etc.) before download saving and enforces `BROWSER_MAX_DOWNLOAD_BYTES` (default 25 MB).

---

## 3. Registered Browser Tools (25 Tools)

- **Sessions**: `browser_create_session`, `browser_list_sessions`, `browser_create_page`, `browser_switch_page`, `browser_close_page`, `browser_close_session`
- **Navigation**: `browser_navigate`, `browser_go_back`, `browser_go_forward`, `browser_reload`
- **Inspection**: `browser_get_page_info`, `browser_get_visible_text`, `browser_get_links`, `browser_get_headings`, `browser_get_buttons`, `browser_get_forms`
- **Interaction**: `browser_click`, `browser_fill`, `browser_select_option`, `browser_check`, `browser_uncheck`, `browser_press_key`, `browser_scroll`
- **Capture**: `browser_screenshot`, `browser_download`

All 25 tools integrate with `AIOrchestrator` (`OrchestrationIntent.BROWSER_TASK`) and execute exclusively through `PermissionManager` -> `ToolRegistry.execute_authorized()` -> Phase 6 `AutomationEngine`.

---

## 4. Configuration Settings (`backend/app/core/config.py`)

| Setting | Default | Description |
|---|---|---|
| `BROWSER_DEFAULT_HEADLESS` | `true` | Launch Chromium headlessly by default |
| `BROWSER_ALLOW_VISIBLE_MODE` | `false` | Permit `headless=false` session requests when true |
| `BROWSER_MAX_SESSIONS` | `3` | Maximum concurrent active Chromium sessions |
| `BROWSER_MAX_PAGES_PER_SESSION` | `6` | Maximum open tabs per managed session |
| `BROWSER_IDLE_TIMEOUT_SECONDS` | `900.0` | Idle cleanup threshold (seconds) |
| `BROWSER_OPERATION_TIMEOUT_SECONDS` | `15.0` | Playwright navigation/locator timeout (seconds) |
| `BROWSER_MAX_DOWNLOAD_BYTES` | `26214400` | Maximum allowed file download size (25 MB) |
| `BROWSER_ALLOWED_LOCAL_HOSTS` | `[]` | Explicit loopback hosts permitted for local dev testing |

---

## 5. Desktop Workspace

The monochrome **Browser** navigation view (`desktop/src/pages/Browser/Browser.tsx`) provides isolated Chromium session cards, tab strips, SSRF-guarded navigation controls Dispatching through `/api/v1/tools/*`, an untrusted-content inspection panel (`TEXT`, `HEADINGS`, `LINKS`, `BUTTONS`, `FORMS`), controlled locator interaction with inline `<ApprovalDialog />`, PNG/JPEG screenshot previews, approved downloads, and a live `browser.*` WebSocket event stream.
