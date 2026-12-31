# Two-Hour Stability Soak Test Report (`0.14.0-rc.1`)

| Field | Value |
| --- | --- |
| **Overall 2-Hour Requirement Status** | **PARTIAL (Enhanced Harness Verified Cleanly on Electron 45.8.3 Build for 123.5s; Continuous 120-Minute Unattended Run Pending Dedicated Execution Window)** |
| **Soak Runner Script** | `scripts/run-two-hour-soak.ps1` |
| **Tested Binary Pair** | `desktop/release/win-unpacked/Personal Automation Bot.exe` (Electron `45.8.3`, `0.14.0-rc.1`) + `resources/backend/pab-backend.exe` |

---

## 1. Honest Execution Disclosure & Boundary

1. **Continuous `02:00:00` Window Constraint**: During interactive execution, server restarts and session window bounds prevent guaranteeing an uninterrupted **120-minute** hold inside a single coding-agent turn. Per strict verification policy, the 120-minute gate is explicitly classified as **`PARTIAL`** and **never misrepresented as `PASS`**.
2. **Verified Harness & Instrumentation Enhancements (`Phase 15.1`)**: Updated `scripts/run-two-hour-soak.ps1` to monitor every required metric simultaneously without WMI/CIM dependencies:
   - Electron family working-set RSS (`electron_rss_mb`), cumulative CPU (`electron_cpu_s`), and process count (`electron_procs`)
   - Packaged backend working-set RSS (`backend_rss_mb`), CPU (`backend_cpu_s`), process count (`backend_procs`), handle count (`backend_handles`), thread count (`backend_threads`)
   - REST `/api/v1/health` (`health_ok`), SQLite `PRAGMA integrity_check` (`integrity_ok`), SQLite file size (`db_size_bytes`), end-to-end latency (`latency_ms`)
   - Live `/ws` WebSocket `connected` + `ping`/`pong` verification (`ws_ok`)
   - Crash/restart detection, duplicate backend detection, and graceful `CloseMainWindow` teardown.

---

## 2. Observed Packaged Soak Telemetry (`123.5s` Phase 15.1 Post-Remediation Run)

- **Started (UTC)**: `2026-12-31T10:03:05.2290187Z`
- **Ended (UTC)**: `2026-12-31T10:05:08.7498008Z`
- **Mode**: `packaged_electron_and_backend` (Port `55272`)
- **Electron Main PID**: `9468` (stable, `0` restarts, `4–5` Chromium helper processes)
- **Packaged Backend PID**: `3896` (stable, `1` process continuously, `0` restarts, clean shutdown exit)
- **Samples Collected**: `7` (`health_ok=True`, `integrity_ok=True`, `ws_ok=True` on `7/7` samples)
- **Latency Range**: `49.8 ms` – `159.5 ms`
- **Electron Family RSS**: `386.31 MB` min – `488.92 MB` max (`CPU`: `2.16s -> 5.56s`)
- **Backend RSS**: `119.82 MB` min – `125.27 MB` max (`CPU`: `1.66s -> 2.33s`, `handles`: `222–227`, `threads`: `7–10`)
- **DB File Size**: `4096` bytes steady (WAL active)
- **Crash / Error Count**: `0`
- **Machine Verdict**: `PARTIAL_SHORT_SOAK`

| Elapsed (s) | Health | SQLite Integrity | WS `ping/pong` | Latency (ms) | Electron RSS (MB) / CPU (s) | Backend RSS (MB) / CPU (s) / Handles | DB Size |
| ---: | :---: | :---: | :---: | ---: | :---: | :---: | ---: |
| `2.5` | `True` | `True` | `True` | `159.5` | `420.02` / `2.16s` (`4` procs) | `119.82` / `1.66s` / `222` | `4096` |
| `22.8` | `True` | `True` | `True` | `60.2` | `423.26` / `4.64s` (`4` procs) | `122.47` / `1.81s` / `227` | `4096` |
| `42.9` | `True` | `True` | `True` | `52.8` | `390.71` / `4.82s` (`4` procs) | `124.04` / `1.89s` / `227` | `4096` |
| `63.0` | `True` | `True` | `True` | `49.8` | `388.30` / `4.85s` (`4` procs) | `122.86` / `1.98s` / `227` | `4096` |
| `83.1` | `True` | `True` | `True` | `57.7` | `387.87` / `4.90s` (`4` procs) | `124.66` / `2.08s` / `224` | `4096` |
| `103.2` | `True` | `True` | `True` | `63.6` | `386.31` / `5.02s` (`4` procs) | `125.27` / `2.12s` / `224` | `4096` |
| `123.3` | `True` | `True` | `True` | `51.3` | `488.92` / `5.56s` (`5` procs) | `123.10` / `2.33s` / `224` | `4096` |

---

## 3. Running the Full 2-Hour Unattended Release Gate

Execute directly in a standard Windows PowerShell console (without Sandbox/AppContainer restrictions, leaving the temporary window open until exit):

```powershell
.\scripts\run-two-hour-soak.ps1 -DurationMinutes 120 -IntervalSeconds 60 -OutputDir C:\temp\pab-2hr-soak
```

Pass criteria for `Verdict = PASS`:
- `actual_duration_seconds >= 7195` (`120` uninterrupted minutes)
- `crash_or_restart_events` empty & `failures` empty
- `health_ok=True`, `integrity_ok=True`, `ws_ok=True` on 100% of samples
- Graceful shutdown leaves `0` orphaned `pab-backend.exe` or `Personal Automation Bot.exe` processes.
