# Two-Hour Stability Soak Test Report (`0.14.0-rc.1`)

| Field | Value |
| --- | --- |
| **Overall 2-Hour Requirement Status** | **PARTIAL (Harness Verified & Short Sample Passed; Full 02:00:00 Wall-Clock Soak Pending Unattended Execution)** |
| **Soak Runner Script** | `scripts/run-two-hour-soak.ps1` |
| **Tested Binary Pair** | `desktop/release/win-unpacked/Personal Automation Bot.exe` + `resources/backend/pab-backend.exe` (`0.14.0-rc.1`, post-Phase 15 hardening build) |

---

## 1. Honest Execution Disclosure

Per strict Phase 15 release verification policy, an unattended continuous **120-minute (`02:00:00`)** wall-clock run could not fit inside this interactive turn without abbreviating reality, and therefore **is NOT marked PASS**.

Instead:
1. A reusable unattended Windows PowerShell 2-hour soak runner (`scripts/run-two-hour-soak.ps1`) defaulting to `-DurationMinutes 120 -IntervalSeconds 60` was built using WMI-free Win32 process telemetry (`Get-Process`), isolated `%APPDATA%` / `%LOCALAPPDATA%` / `--user-data-dir`, live HTTP health & SQLite `PRAGMA integrity_check` polling, periodic SQLite read/write workloads, orphan checks, and automatic `PASS` vs `PARTIAL_SHORT_SOAK` vs `FAIL` classification.
2. A live **125.7-second** verification soak (`-DurationMinutes 2 -IntervalSeconds 20`) was executed against the rebuilt packaged `Personal Automation Bot.exe` + `pab-backend.exe` (`0.14.0-rc.1`) to prove every instrumentation path works end-to-end.

---

## 2. Observed Packaged Soak Telemetry (`125.7s` Verification Sample)

- **Started (UTC)**: `2026-12-30T20:20:31.6924984Z`
- **Ended (UTC)**: `2026-12-30T20:22:37.4355363Z`
- **Mode**: `packaged_electron_and_backend` (Port `51519`)
- **Electron Main PID**: `11780` (stable, 0 restarts)
- **Packaged Backend PID**: `8164` (stable, 0 restarts, exited cleanly on shutdown)
- **Samples Collected**: `7` (`health=True`, `integrity_ok=True` across 7/7 samples)
- **Latency Range**: `48.9 ms` – `92.9 ms`
- **Electron Family RSS**: `455.48 MB` min – `520.23 MB` max (`486.88 MB` at final sample)
- **Backend RSS**: `118.91 MB` min – `127.71 MB` max
- **Crash / Error Count**: `0`
- **Machine Verdict**: `PARTIAL_SHORT_SOAK`

| Elapsed (s) | Health | SQLite Integrity | API+Diag Latency (ms) | Electron Family RSS (MB) | Backend RSS (MB) |
| ---: | :---: | :---: | ---: | ---: | ---: |
| `4.8` | `True` | `True` | `74.5` | `496.43` | `118.91` |
| `25.0` | `True` | `True` | `49.3` | `484.69` | `121.30` |
| `45.1` | `True` | `True` | `48.9` | `455.48` | `122.48` |
| `65.1` | `True` | `True` | `61.3` | `494.25` | `122.80` |
| `85.2` | `True` | `True` | `50.0` | `514.95` | `125.45` |
| `105.3` | `True` | `True` | `92.9` | `520.23` | `126.45` |
| `125.4` | `True` | `True` | `50.2` | `486.88` | `127.71` |

---

## 3. Running the Full 2-Hour Unattended Release Gate

Run the complete 120-minute soak test before final GA release sign-off:

```powershell
.\scripts\run-two-hour-soak.ps1 -DurationMinutes 120 -IntervalSeconds 60 -OutputDir C:\temp\pab-2hr-soak
```

Pass criteria for `Verdict = PASS`:
- `actual_duration_seconds >= 7195` (`120` minutes)
- `crash_or_restart_events` empty
- `failures` empty (`health=True`, `integrity_ok=True` on every sample)
- Graceful window shutdown completes cleanly with zero orphaned `pab-backend.exe` processes
- Attach generated `soak_metrics.csv` and `soak_summary.json` to the GA release sign-off record.
