# Clean Windows 11 Installation Test Guide

This repeatable checklist verifies Personal Automation Bot on a clean Windows 11 host with **no Python, Node.js, Git repository, or developer `.env` configuration installed**.

---

## 1. Environment Preconditions

Confirm before installation:
- Fresh Windows 11 (x64) VM or clean test account.
- Neither `python.exe` nor `node.exe` is on system `PATH`.
- `%APPDATA%\Personal Automation Bot` does not exist.
- `%LOCALAPPDATA%\Programs\Personal Automation Bot` does not exist.
- Optional hash check before running installer:

```powershell
Get-FileHash .\Personal-Automation-Bot-Setup.exe -Algorithm SHA256
```

---

## 2. Installation Steps

1. Double-click `Personal-Automation-Bot-Setup.exe`.
   - If the executable is unsigned (Release Candidate `0.14.0-rc.1`), Windows SmartScreen may prompt *More info -> Run anyway*.
2. Select installation destination (default: `%LOCALAPPDATA%\Programs\Personal Automation Bot`).
3. Keep Start Menu and Desktop shortcut options enabled cleanly and finish setup.
4. Confirm artifacts exist:
   - `%LOCALAPPDATA%\Programs\Personal Automation Bot\Personal Automation Bot.exe`
   - `%LOCALAPPDATA%\Programs\Personal Automation Bot\resources\backend\pab-backend.exe`
   - `%LOCALAPPDATA%\Programs\Personal Automation Bot\Uninstall Personal Automation Bot.exe`
   - Start Menu & Desktop shortcuts for **Personal Automation Bot**.
   - Registered entry in *Windows Settings -> Apps -> Installed apps* (`0.14.0-rc.1`).
   - Confirm zero `.env`, `.db`, or `.vault` files exist inside the installation directory.

---

## 3. First Launch & Persistence Checks

1. Launch **Personal Automation Bot** from the Desktop or Start Menu shortcut.
2. Verify the dark monochrome `#111111` window opens and reaches **Connected** status cleanly without requiring Python/Node.
3. Verify `%APPDATA%\Personal Automation Bot\storage\` contains:
   - `database\personal_automation_bot.db`
   - `logs\app.log` and `logs\electron-shell.log`
   - `backups\`
4. Open **Settings -> Application** cleanly:
   - Confirm `Packaged Electron App`, `INTEGRITY OK`, `WAL` mode, and `alembic_current == alembic_head`.
   - Click **Create Backup** and confirm a verified `pab-backup-manual-*.db` snapshot appears.
   - Click **Export Diagnostics** and inspect the downloaded JSON to confirm tokens/secrets/profile names are redacted.

---

## 4. Clean Uninstallation & Data Retention

1. Close Personal Automation Bot and verify Task Manager has zero running `pab-backend.exe` or `Personal Automation Bot.exe` processes.
2. Uninstall from *Settings -> Apps -> Installed apps -> Personal Automation Bot*.
3. Confirm installation binaries, Start Menu shortcut, Desktop shortcut, and Uninstall registry entry are removed.
4. Confirm `%APPDATA%\Personal Automation Bot\storage\` (including `personal_automation_bot.db` and `backups\`) remains preserved cleanly (`deleteAppDataOnUninstall: false`).
5. Delete `%APPDATA%\Personal Automation Bot` manually if full machine wipe is desired.
