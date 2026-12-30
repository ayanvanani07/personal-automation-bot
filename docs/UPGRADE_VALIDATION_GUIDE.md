# Application Upgrade Validation Guide

## Overview

When upgrading Personal Automation Bot from an earlier version to `0.14.0-rc.1` (or newer), all application binaries live inside `%LOCALAPPDATA%\Programs\Personal Automation Bot` (or chosen directory), while persistent data lives inside `%APPDATA%\Personal Automation Bot\storage\`. Upgrades must never overwrite user data silently.

---

## 1. Current Packaging Availability Boundary

- Prior to `0.13.0`, releases were development workspace milestones without a distributed standalone `.exe` installer.
- Consequently:
  - **Automated schema upgrade validation**: Tested against SQLite databases initialized at earlier Alembic revisions (`24add0eb33ca`, `5111e9a51258`, `e6d5701ecdb9`, `4f5c5be70e7f`) containing preserved conversations, settings, workflows, schedules, and integration records, upgraded forward to `cf46c05aed63`.
  - **GUI installer-over-installer upgrade (`0.13.0 -> 0.14.0-rc.1`)**: Can be executed end-to-end cleanly on Windows using the `0.13.0` setup executable followed by `0.14.0-rc.1` setup executable.

---

## 2. Standard Upgrade Validation Procedure

1. With version N installed, launch the app and create:
   - At least one AI Assistant conversation and setting
   - A manual SQLite backup (**Settings -> Application -> Create Backup**)
   - Sample workflow, schedule, memory, and DPAPI credential
2. Exit version N cleanly.
3. Run the new installer (`Personal-Automation-Bot-Setup.exe` for version N+1) targeting the same installation folder.
4. Launch the upgraded app.
5. Verify:
   - `pab-backup-pre_migration-*.db` is created automatically inside `%APPDATA%\Personal Automation Bot\storage\backups\` when pending Alembic revisions exist.
   - All pre-existing conversations, workflows, schedules, memories, settings, and DPAPI credentials remain intact (`GET /api/v1/system/diagnostics` reports `integrity_ok: true` and `alembic_current == alembic_head`).
   - Closing the upgraded app terminates `pab-backend.exe` cleanly.

---

## 3. Failed Migration Recovery Procedure

If an upgrade encounters a migration error:
1. Inspect `%APPDATA%\Personal Automation Bot\storage\logs\app.log` (the backend logs the exact `pre_migration` backup filename created immediately prior to `command.upgrade`).
2. Locate `%APPDATA%\Personal Automation Bot\storage\backups\pab-backup-pre_migration-*.db`.
3. Reinstall the previous working application version (if needed) and restore the pre-migration snapshot via **Settings -> Application -> SQLite Backups & Recovery -> Restore** (or copy the verified backup over `database\personal_automation_bot.db` while the app is closed).
