# Clean Windows 11 VM Verification Report & Protocol

| Field | Value |
| --- | --- |
| **Application Version** | `0.14.0-rc.1` (Phase 15.1 Electron 45.8.3 rebuild) |
| **Audit / Verification Status** | **BLOCKED (No Clean Windows 11 VM Provisioned in Environment)** |
| **Target Artifact** | `desktop/release/Personal-Automation-Bot-Setup.exe` (`184,082,727` bytes, SHA-256 `BE130A2A77293790C7BBC2986BDD832351FE89CF89F16FB0693B081CBDBFA4D8`) |
| **Blocker Reason** | Current workstation (`Windows 11 10.0.26300`) has Python 3.13.13, Node.js v26.3.1, and repository `.venv` preinstalled; no isolated clean Windows 11 VM/Sandbox without runtimes is available. |

---

## 1. Honest Execution Record (What Was vs. Was Not Verified)

- **Clean Windows 11 VM (Zero Python / Zero Node.js)**: **BLOCKED — NOT EXECUTED** because this workstation is an active development host and no separate unprovisioned Windows 11 VM or Windows Sandbox session was attached.
- **On-Host Isolated Packaging & Installer Smoke Tests**: Executed against isolated `%APPDATA%` / `%LOCALAPPDATA%` / temporary installation directories during Phases 13–15 (`test_native_electron_app.py`, `scripts/validate-rc.ps1 -TestInstaller`), confirming silent install, isolated backend startup without `.venv` dependency inside `win-unpacked`, shortcut creation, uninstall entry registration, and user-data preservation. However, per strict verification policy, **on-host isolated runs do NOT substitute for a clean VM test** (for example, host system DLLs or global PATH entries could mask missing transitive runtime redistributables on an empty Windows 11 image).

---

## 2. Clean Windows 11 VM Execution Checklist (Operator Procedure)

Execute the following procedure inside a fresh Windows 11 x64 VM (or Windows Sandbox `.wsb` configuration with networking optionally enabled/disabled) where `where python` and `where node` both return exit code `1`:

### Pre-Flight Environment Assertion
```powershell
where.exe python   # Must report: INFO: Could not find files for the given pattern(s).
where.exe node     # Must report: INFO: Could not find files for the given pattern(s).
Test-Path "$env:APPDATA\Personal Automation Bot" # Must be False
```

### Step-by-Step Verification Matrix

| Check # | Verification Step | Pass Criteria |
| --- | --- | --- |
| 1 | Verify installer SHA-256 against `Personal-Automation-Bot-Setup.exe.sha256` | Exact hash match |
| 2 | Double-click `Personal-Automation-Bot-Setup.exe` (or run `/S` silent test) | Installs cleanly into `%LOCALAPPDATA%\Programs\Personal Automation Bot` without admin elevation or missing VC++ runtime DLL errors |
| 3 | Inspect Start Menu & Desktop shortcuts + *Installed Apps* registry | Shortcuts work; `Personal Automation Bot` version `0.14.0-rc.1` registered |
| 4 | Cold-launch `Personal Automation Bot` without `.env`, Python, or Node | Window opens with `#111111` theme, `pab-backend.exe` boots automatically, `/api/v1/health` reaches `connected` |
| 5 | Verify `%APPDATA%\Personal Automation Bot\storage\` initialization | SQLite `personal_automation_bot.db`, `backups/`, `logs/app.log`, and `logs/electron-shell.log` created cleanly outside install folder |
| 6 | Restart application twice and verify conversation/settings persistence | Created conversation & non-secret settings persist across restarts; `0` orphan `pab-backend.exe` processes remain after exit |
| 7 | Run `Settings -> Application -> Create Backup` & `Export Diagnostics` | Verified healthy SQLite backup snapshot and redacted JSON diagnostic bundle generated |
| 8 | Uninstall via Windows *Settings -> Installed apps* (preserve user data) | Program binaries and shortcuts removed; `%APPDATA%\Personal Automation Bot\storage\` preserved |
| 9 | Reinstall `0.14.0-rc.1` over preserved data directory and launch | Existing conversation loads immediately with pre-migration backup snapshot recorded |

Record VM OS build, exact installer SHA-256 tested, screenshots, and PASS/FAIL per row before signing off GA release.
