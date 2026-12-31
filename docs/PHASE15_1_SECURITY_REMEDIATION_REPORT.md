# Phase 15.1 — Security Remediation & Release Verification Closure Report (`0.14.0-rc.1`)

**Date**: December 31, 2026  
**Repository / Branch**: `personal-automation-bot` / `main` (`0.14.0-rc.1`)  
**Target Platform**: Windows 11 x64 (`10.0.26300`)

---

## 1. Executive Summary

Phase 15.1 resolves the actionable software security remediation items carried forward from Phase 15 and updates the external release-gate verification posture cleanly without altering core architecture:

1. **npm Dependency Security Remediation (`PASS` for critical/high & production runtime)**: Upgraded `electron` (`34.5.8 -> 45.8.3`), `electron-builder` (`25.1.8 -> 26.18.1`), `esbuild` (`0.24.2 -> 0.25.12`), added a controlled npm `"overrides": { "tar": "^8.2.3" }` patch, ran non-breaking `npm audit fix`, updated `.github/workflows/windows-release.yml` CI Node runtime from `20` to `22` (`electron@45.8.3` requires `>= 22.12.0`), added `font-src 'self' data:` to `desktop/index.html` CSP for Electron 45 compatibility, and migrated `desktop/electron-builder.yml` from `signAndEditExecutable: false` to `signExecutable: false` (`electron-builder` v26 metadata/icon preservation). Reduced build vulnerabilities from **19 (1 critical, 13 high, 5 moderate)** down to **0 critical, 0 high, 7 moderate (build-tooling-only `minimatch` / `semver` inside `app-builder-lib@26.18.1`)**, while production runtime stays at **0 vulnerabilities** (`npm audit --omit=dev`). See [DEPENDENCY_SECURITY_REMEDIATION.md](DEPENDENCY_SECURITY_REMEDIATION.md).
2. **Browser DNS-Rebinding & Local-Host Override Hardening (`PASS`)**: Hardened `browser_security.py`, `browser_context.py`, `browser_firewall.py`, `navigation.py`, `browser_factory.py`, and `core/config.py` so `browser_allowed_local_hosts` rejects wildcards/LAN/metadata/port tricks, enforces strict loopback-only DNS resolution across **all** returned records, adds navigation-scoped DNS IP pinning (`pinned_host_ips`), revokes local-host override across `public -> private/local` and `local -> public -> local` redirect/subresource chains, and disables non-proxied WebRTC UDP. Added 6 comprehensive regression tests in `backend/tests/unit/test_phase15_1_browser_ssrf.py`. See [BROWSER_SSRF_REMEDIATION.md](BROWSER_SSRF_REMEDIATION.md).
3. **Final Packaged Build & Binary Integrity (`PASS`)**: Rebuilt frozen PyInstaller backend (`pab-backend.exe`) and Windows x64 NSIS installer (`desktop/release/Personal-Automation-Bot-Setup.exe`: **`184,082,727` bytes**, SHA-256 **`BE130A2A77293790C7BBC2986BDD832351FE89CF89F16FB0693B081CBDBFA4D8`**, **`NotSigned`**, **`LeakedCount=0`**) and verified Electron 45.8.3 native startup & IPC sandbox flags cleanly in `tests/e2e/test_native_electron_app.py`. Also resolved a real-host Windows performance bug where `find_matching_processes()` and `WindowInspectorService.list_windows()` walked `psutil.Process.parents()` per process/window (`~26.5s+`, occasionally tripping the `30.0s` execution step timeout in unsandboxed host workflow runs), bringing combined host execution down to `~2.6s` with regression test coverage in `tests/unit/test_windows_automation.py`.
4. **Honest External Release Gates (`PARTIAL` / `BLOCKED`)**:
   - **Two-Hour Soak (`PARTIAL`)**: Enhanced `scripts/run-two-hour-soak.ps1` with CPU, WebSocket (`ws_ok`), process count, and `db_size_bytes` checks and verified **123.5s (`7` samples)** cleanly on Electron 45.8.3 + backend (`0` crashes/errors); full uninterrupted `02:00:00` soak remains pending unattended execution on a standalone host/window (`TWO_HOUR_STABILITY_TEST_REPORT.md`).
   - **Clean Windows 11 VM (`BLOCKED`)**, **Live Google/GitHub OAuth & Ollama (`BLOCKED`)**, and **Authenticode Signing (`BLOCKED`)**: Verified unavailable in this workspace; exact operator execution procedures and readiness checklists updated cleanly.

---

## 2. Updated Packaging Artifacts

| Artifact | Version | Size (bytes) | SHA-256 | Signature |
| --- | --- | ---: | --- | --- |
| `desktop/release/Personal-Automation-Bot-Setup.exe` | `0.14.0-rc.1` | `184,082,727` | `BE130A2A77293790C7BBC2986BDD832351FE89CF89F16FB0693B081CBDBFA4D8` | `NotSigned` |
| `desktop/release/win-unpacked/Personal Automation Bot.exe` | Electron `45.8.3` | `251,026,432` | `ASAR integrity enabled` | `NotSigned` |
| `backend/dist/pab-backend/pab-backend.exe` | Python `3.13.13` / FastAPI `0.170.3` | Built via `backend.spec` | Zero `.env`/`.db`/`.vault` leaks | `NotSigned` |

*(Note: When running native Electron 45.8.3 binaries inside a Windows AppContainer sandbox without `ALL APPLICATION PACKAGES` `*S-1-15-2-1` folder read ACLs, Chromium `install_dir_access.cc:52` refuses launch cleanly; normal desktop execution and `BypassSandbox` validation succeed cleanly.)*
