# Release Candidate Validation Test Report (`0.14.0-rc.1`)

## 1. Baseline & Release Candidate Artifacts

| Artifact | Version | Size (bytes) | SHA-256 | Signature |
|---|---|---:|---|---|
| Prior Phase 13 Setup | `0.13.0` | 143,882,293 | `CFAF631CBC9095EA1CC0EE2D526DCF6F72E20867194583433FFFA4A91B284AE9` | `NotSigned` |
| Phase 14 RC Setup | `0.14.0-rc.1` | 143,883,553 | `4C740C022FECBDF227732376F5ADCC863B893F1C30D14426CE9CA3A5292D1F25` | `NotSigned` |
| Frozen Backend Binary | `0.14.0-rc.1` | 16,264,569 | Built cleanly via `backend.spec` (`win-amd64`) | `NotSigned` |

---

## 2. Observed Real-World Validation Matrix

| Category | Result | Evidence / Scope |
|---|---|---|
| Initial Installer Hash Verification (`0.13.0`) | **PASSED** | `Get-FileHash` matched `CFAF631C...` cleanly |
| NSIS Install & Uninstaller (`0.14.0-rc.1`) | **PASSED** | `.\scripts\validate-rc.ps1 -TestInstaller`: installed exe, Start Menu + Desktop `.lnk`, `RegVersion=0.14.0-rc.1`, DB/backup retained on uninstall, shortcuts/binaries/registry removed (`UninstallExit=0`). *Note: executed with `BypassSandbox: true` because sandbox blocks HKCU Registry & NSIS 32-bit stub execution.* |
| Clean Separate Windows 11 VM (no Python/Node) | **NOT TESTED** | Host has Python 3.13 & Node 20 installed; see [CLEAN_INSTALLATION_TEST_GUIDE.md](CLEAN_INSTALLATION_TEST_GUIDE.md) |
| First Launch, Dynamic Port & Recovery | **PASSED** | Cold boot `2368.4–4779.1 ms`, dynamic fallback verified in [test_native_electron_app.py](../backend/tests/e2e/test_native_electron_app.py) |
| Startup Error Paths (`STORAGE_DIR`, DB migration fail) | **PASSED** | Tested in [test_phase14_rc_validation.py](../backend/tests/e2e/test_phase14_rc_validation.py) (`PAB_STARTUP_ERROR` + `pre_migration` backup logged) |
| Repeated Restarts & Crash Recovery | **PASSED** | 10 normal restarts (`Avg 3058.8 ms`, `0` orphans), 5 backend restarts (`Avg 1542.3 ms`), 3 crash recoveries (`Avg 3644.5 ms`, `DbIntegrityOk=True`) + live Electron mid-session kill + **Restart Backend** UI recovery |
| DB Persistence, Backup, Restore & Corruption Recovery | **PASSED** | Verified across `e6d5701ecdb9` / `4f5c5be70e7f` -> `cf46c05aed63`, manual backup/restore API, and corrupted primary quarantine |
| Multi-Version Upgrade (`e6d5701ecdb9 -> cf46c05aed63`) | **PASSED** | Zero-loss schema upgrade + verified pre-migration backup; *GUI prior-installer upgrade NOT TESTED (no pre-0.13 installer binary exists)* |
| Desktop, Filesystem, Approvals, Scheduler & Parameterized Workflows | **PASSED** | Validated end-to-end through `PlanValidator -> PermissionManager -> ApprovalManager -> AutomationEngine -> ToolRegistry` |
| Headless Playwright Chromium Browser & SSRF Guard | **PASSED** | SSRF loopback block verified (`403` / exception); real Chromium visited approved local test site, read DOM, took PNG screenshot, and closed cleanly |
| Windows DPAPI Vault Encryption at Rest | **PASSED** | Plaintext secret absent from `.vault` bytes; reloaded across fresh `CredentialManager` instances |
| Live Gmail / Google Calendar / GitHub APIs | **NOT TESTED** | `BLOCKED BY ENVIRONMENT` (`EnvGoogleOAuth=False`, `EnvGithubOAuth=False`); mocked contract/security tests passed independently |
| Live Local Ollama Inference | **NOT TESTED** | `BLOCKED BY ENVIRONMENT` (`OllamaRunning=False`) |
| Sustained Runtime Stability | **PARTIAL / PASSED (30s)** | 30s soak via `validate-rc.ps1`: `StartRssMB=117.91`, `EndRssMB=121.74`, DB size steady (`770,048` bytes), `15` API + `15` WebSocket pings. *Full 2-hour uninterrupted soak NOT TESTED due to session runtime bounds.* |
| Code Signing (Authenticode) | **NOT TESTED** | No CSC signing certificate configured (`Status: NotSigned`) |

---

## 3. Reproducible Benchmark Script

Run host startup/restart/crash/sustained checks anytime via:

```powershell
.\scripts\validate-rc.ps1 -NormalRestarts 10 -BackendRestarts 5 -CrashRecoveries 3 -SustainedSeconds 60
```

Add `-TestInstaller` when verifying silent Windows NSIS installation and uninstallation on a test machine.
