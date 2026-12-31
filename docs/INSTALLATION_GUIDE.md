# Windows Installation Guide — Personal Automation Bot

## System Requirements

- **Operating System**: Windows 11 (64-bit) / Windows 10 (64-bit, build 19045+)
- **Architecture**: x64
- **Memory**: 8 GB RAM recommended (more required only if running large local Ollama models)
- **Disk Space**: ~600 MB free for the application install + storage for local database/logs/artifacts
- **End-User Prerequisites**: None for core desktop execution (Python and Node.js are bundled inside the installer). Optional external services:
  - **Ollama** (`http://localhost:11434`) for primary zero-cost local AI inference
  - **Google Gemini**, **Groq**, or **OpenRouter** free-tier API keys (stored encrypted in the Windows DPAPI vault via **Settings -> AI Configuration**)
  - **Playwright Chromium** if using Browser Automation tools
  - **Google OAuth / GitHub OAuth credentials** if using connected external accounts

---

## Installing via Setup Wizard

1. Download `Personal-Automation-Bot-Setup.exe` (`0.14.0-rc.1`).
2. Verify the installer hash (`51B1DDEF9DF68AC51D01790673827A8A4717679159924F41B80F73F0C993602A` for the Phase 15.2 RC binary): `Get-FileHash Personal-Automation-Bot-Setup.exe -Algorithm SHA256`.
3. Double-click `Personal-Automation-Bot-Setup.exe` to launch the NSIS installer (if unsigned, click *More info -> Run anyway* on the SmartScreen prompt).
4. Choose the installation directory (defaults to a per-user Windows location such as `%LOCALAPPDATA%\Programs\Personal Automation Bot` so administrator elevation is not required).
5. Complete installation. Desktop and Start Menu shortcuts (`Personal Automation Bot`) are created automatically.
6. Launch **Personal Automation Bot** from the Start Menu or Desktop shortcut. See [Clean Installation Test Guide](CLEAN_INSTALLATION_TEST_GUIDE.md) and [Clean Windows 11 VM Verification](CLEAN_WINDOWS11_VM_VERIFICATION.md) for clean-machine validation status and checklists.

---

## Where Your Data Is Stored

User data is intentionally isolated from the executable installation folder so updates and uninstalls never overwrite personal data:

- **Application Binaries**: `%LOCALAPPDATA%\Programs\Personal Automation Bot` (or chosen install dir)
- **Persistent Storage (`STORAGE_DIR`)**: `%APPDATA%\Personal Automation Bot\storage\`
  - SQLite database: `database\personal_automation_bot.db`
  - Pre-migration & manual SQLite backups: `backups\`
  - Redacted application & shell logs: `logs\app.log`, `logs\electron-shell.log`
  - DPAPI-encrypted credential vault: `credentials.vault` (encrypted for your Windows account via DPAPI)
  - Browser captures & reports: `artifacts\`

---

## Upgrading & Uninstalling

- **Upgrading**: Run a newer `Personal-Automation-Bot-Setup.exe` over your existing install. When the updated backend launches, it checks SQLite integrity, automatically creates a `pab-backup-pre_migration-*.db` snapshot in `%APPDATA%\Personal Automation Bot\storage\backups\`, and runs forward Alembic migrations while preserving existing conversations, schedules, settings, memories, and workflows.
- **Uninstalling**: Uninstall via Windows *Settings -> Apps -> Installed apps -> Personal Automation Bot*. Program binaries are removed cleanly while `%APPDATA%\Personal Automation Bot\storage\` is preserved (`deleteAppDataOnUninstall: false`). Delete `%APPDATA%\Personal Automation Bot` manually only if you wish to erase all local data permanently.
