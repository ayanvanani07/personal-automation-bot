[CmdletBinding()]
param(
    [int]$DurationMinutes = 120,
    [int]$IntervalSeconds = 60,
    [switch]$BackendOnly,
    [string]$OutputDir
)

$ErrorActionPreference = "Stop"

if ($DurationMinutes -lt 1) {
    throw "DurationMinutes must be at least 1."
}
if ($IntervalSeconds -lt 5) {
    throw "IntervalSeconds must be at least 5."
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
$PackagedElectronExe = Join-Path $RepoRoot "desktop\release\win-unpacked\Personal Automation Bot.exe"
$PackagedBackendExe = Join-Path $RepoRoot "desktop\release\win-unpacked\resources\backend\pab-backend.exe"
if (-not (Test-Path $PackagedBackendExe)) {
    $PackagedBackendExe = Join-Path $RepoRoot "backend\dist\pab-backend\pab-backend.exe"
}

if (-not $BackendOnly -and -not (Test-Path $PackagedElectronExe)) {
    throw "Packaged Electron binary not found at $PackagedElectronExe. Run .\scripts\build.ps1 -Package first."
}
if (-not (Test-Path $PackagedBackendExe)) {
    throw "Packaged backend binary not found at $PackagedBackendExe. Run .\scripts\build.ps1 -Package first."
}

function Get-FreeLoopbackPort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = $listener.LocalEndpoint.Port
    $listener.Stop()
    return $port
}

function Test-WebSocketConnectivity {
    param([int]$Port)
    $ws = [System.Net.WebSockets.ClientWebSocket]::new()
    $cts = [System.Threading.CancellationTokenSource]::new(5000)
    try {
        $uri = [Uri]("ws://127.0.0.1:$Port/ws")
        $null = $ws.ConnectAsync($uri, $cts.Token).GetAwaiter().GetResult()
        $recvBuf = [byte[]]::new(4096)
        $seg = [System.ArraySegment[byte]]::new($recvBuf)
        $res1 = $ws.ReceiveAsync($seg, $cts.Token).GetAwaiter().GetResult()
        $msg1 = [System.Text.Encoding]::UTF8.GetString($recvBuf, 0, $res1.Count)
        if ($msg1 -notlike '*"connected"*') {
            return $false
        }
        $pingBytes = [System.Text.Encoding]::UTF8.GetBytes("ping")
        $pingSeg = [System.ArraySegment[byte]]::new($pingBytes)
        $null = $ws.SendAsync($pingSeg, [System.Net.WebSockets.WebSocketMessageType]::Text, $true, $cts.Token).GetAwaiter().GetResult()
        $res2 = $ws.ReceiveAsync($seg, $cts.Token).GetAwaiter().GetResult()
        $msg2 = [System.Text.Encoding]::UTF8.GetString($recvBuf, 0, $res2.Count)
        return [bool]($msg2 -like '*"pong"*')
    } catch {
        return $false
    } finally {
        if ($ws.State -eq [System.Net.WebSockets.WebSocketState]::Open) {
            try { $null = $ws.CloseAsync([System.Net.WebSockets.WebSocketCloseStatus]::NormalClosure, "ok", [System.Threading.CancellationToken]::None).GetAwaiter().GetResult() } catch {}
        }
        $ws.Dispose()
        $cts.Dispose()
    }
}

function Get-IsolatedSoakProcesses {
    param([string]$ProcessName, [datetime]$LaunchedAfterLocal)
    $matches = @(Get-Process -Name $ProcessName -ErrorAction SilentlyContinue | Where-Object {
        try { $_.StartTime -ge $LaunchedAfterLocal } catch { $false }
    })
    return $matches
}

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
if (-not $OutputDir) {
    $OutputDir = Join-Path $env:TEMP "pab-soak-$stamp"
}
$IsolatedRoot = Join-Path $OutputDir "runtime"
$RoamingAppData = Join-Path $IsolatedRoot "roaming_appdata"
$LocalAppData = Join-Path $IsolatedRoot "local_appdata"
$ElectronProfile = Join-Path $IsolatedRoot "electron_profile"
$BackendStorage = Join-Path $IsolatedRoot "backend_storage"

New-Item -ItemType Directory -Path $OutputDir, $RoamingAppData, $LocalAppData, $ElectronProfile, $BackendStorage -Force | Out-Null

$CsvPath = Join-Path $OutputDir "soak_metrics.csv"
$JsonPath = Join-Path $OutputDir "soak_summary.json"
$Port = Get-FreeLoopbackPort

$OriginalAppData = $env:APPDATA
$OriginalLocalAppData = $env:LOCALAPPDATA
$OriginalStorageDir = $env:STORAGE_DIR
$OriginalBackendBaseUrl = $env:BACKEND_BASE_URL
$OriginalAutoStart = $env:ELECTRON_AUTO_START_BACKEND
$OriginalRunAsNode = $env:ELECTRON_RUN_AS_NODE

$ElectronProc = $null
$BackendProc = $null
$InitialElectronPid = $null
$InitialBackendPid = $null

$Samples = @()
$Failures = @()
$CrashOrRestartEvents = @()

$StartTime = [DateTime]::UtcNow
$LaunchWindowStartLocal = [DateTime]::Now.AddSeconds(-3)
$TargetEndTime = $StartTime.AddMinutes($DurationMinutes)

try {
    Write-Host ("==> Starting isolated Phase 15 soak run: Mode={0} Duration={1}m Interval={2}s Port={3}" -f ($(if ($BackendOnly) { "BackendOnly" } else { "PackagedElectron+Backend" })), $DurationMinutes, $IntervalSeconds, $Port) -ForegroundColor Cyan

    if ($BackendOnly) {
        $env:STORAGE_DIR = $BackendStorage
        $BackendProc = Start-Process -FilePath $PackagedBackendExe -ArgumentList "--host", "127.0.0.1", "--port", "$Port" -PassThru -WindowStyle Hidden
        $InitialBackendPid = $BackendProc.Id
    } else {
        $env:APPDATA = $RoamingAppData
        $env:LOCALAPPDATA = $LocalAppData
        $env:BACKEND_BASE_URL = "http://127.0.0.1:$Port"
        $env:ELECTRON_AUTO_START_BACKEND = "true"
        Remove-Item Env:STORAGE_DIR -ErrorAction SilentlyContinue
        Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue

        $ElectronProc = Start-Process -FilePath $PackagedElectronExe -ArgumentList "--no-sandbox", "--user-data-dir=$ElectronProfile" -WorkingDirectory (Split-Path -Parent $PackagedElectronExe) -PassThru
        $InitialElectronPid = $ElectronProc.Id
    }

    $Ready = $false
    $BootDeadline = [DateTime]::UtcNow.AddSeconds(35)
    while ([DateTime]::UtcNow -lt $BootDeadline) {
        try {
            $Health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/v1/health" -TimeoutSec 2
            if ($Health.status -eq "ok") {
                $Ready = $true
                break
            }
        } catch {}
        Start-Sleep -Milliseconds 300
    }
    if (-not $Ready) {
        throw "Backend failed health readiness within 35s on port $Port."
    }

    if (-not $BackendOnly) {
        $backendCandidates = @(Get-IsolatedSoakProcesses -ProcessName "pab-backend" -LaunchedAfterLocal $LaunchWindowStartLocal)
        if ($backendCandidates.Count -gt 0) {
            $BackendProc = $backendCandidates[0]
            $InitialBackendPid = $BackendProc.Id
        } else {
            $Failures += "Unable to locate launched pab-backend process via Get-Process."
        }
    }

    "timestamp_utc,elapsed_seconds,health_ok,integrity_ok,ws_ok,latency_ms,electron_rss_mb,electron_cpu_s,electron_procs,backend_rss_mb,backend_cpu_s,backend_procs,backend_handles,backend_threads,db_size_bytes,error" | Set-Content -Path $CsvPath -Encoding UTF8

    $SampleIndex = 0
    $ConvCreated = $null

    while ($true) {
        $NowUtc = [DateTime]::UtcNow
        $ElapsedSeconds = [math]::Round(($NowUtc - $StartTime).TotalSeconds, 1)
        $HealthOk = $false
        $IntegrityOk = $false
        $WsOk = $false
        $LatencyMs = -1.0
        $ElectronRssMb = 0.0
        $ElectronCpuSec = 0.0
        $ElectronProcCount = 0
        $BackendRssMb = 0.0
        $BackendCpuSec = 0.0
        $BackendProcCount = 0
        $BackendHandles = 0
        $BackendThreads = 0
        $DbSizeBytes = 0
        $SampleError = ""

        try {
            if (-not $BackendOnly) {
                $ElectronProc.Refresh()
                if ($ElectronProc.HasExited) {
                    $CrashOrRestartEvents += "Electron exited unexpectedly at ${ElapsedSeconds}s (code=$($ElectronProc.ExitCode))."
                    $SampleError = "Electron exited unexpectedly"
                } else {
                    $electronFamily = @(Get-IsolatedSoakProcesses -ProcessName "Personal Automation Bot" -LaunchedAfterLocal $LaunchWindowStartLocal)
                    $ElectronProcCount = $electronFamily.Count
                    foreach ($ep in $electronFamily) {
                        $ElectronRssMb = [math]::Round($ElectronRssMb + ($ep.WorkingSet64 / 1MB), 2)
                        if ($ep.CPU -ne $null) {
                            $ElectronCpuSec = [math]::Round($ElectronCpuSec + [double]$ep.CPU, 2)
                        }
                    }
                }
            }

            $backendFamily = @(Get-IsolatedSoakProcesses -ProcessName "pab-backend" -LaunchedAfterLocal $LaunchWindowStartLocal)
            $BackendProcCount = $backendFamily.Count
            if ($BackendProc) {
                $bInfo = Get-Process -Id $BackendProc.Id -ErrorAction SilentlyContinue
                if (-not $bInfo -or $bInfo.HasExited) {
                    $CrashOrRestartEvents += "pab-backend.exe exited unexpectedly at ${ElapsedSeconds}s."
                    $SampleError = "Backend exited unexpectedly"
                } else {
                    $BackendRssMb = [math]::Round($bInfo.WorkingSet64 / 1MB, 2)
                    $BackendCpuSec = if ($bInfo.CPU -ne $null) { [math]::Round([double]$bInfo.CPU, 2) } else { 0.0 }
                    $BackendHandles = [int]$bInfo.HandleCount
                    $BackendThreads = [int]$bInfo.Threads.Count
                }
            }
            if ($BackendProcCount -gt 1) {
                $CrashOrRestartEvents += "Unexpected duplicate pab-backend processes ($BackendProcCount) at ${ElapsedSeconds}s."
                $Failures += "Sample $SampleIndex (${ElapsedSeconds}s): Duplicate pab-backend count=$BackendProcCount"
            }

            $Sw = [System.Diagnostics.Stopwatch]::StartNew()
            $HealthRes = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/v1/health" -TimeoutSec 5
            $DiagRes = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/v1/system/diagnostics" -TimeoutSec 5
            $WsOk = Test-WebSocketConnectivity -Port $Port
            $Sw.Stop()

            $LatencyMs = [math]::Round($Sw.Elapsed.TotalMilliseconds, 1)
            $HealthOk = ($HealthRes.status -eq "ok")
            $IntegrityOk = [bool]$DiagRes.database.integrity_ok
            $DbSizeBytes = if ($DiagRes.database.size_bytes) { [long]$DiagRes.database.size_bytes } else { 0 }

            # Periodic real SQLite write/read workload every 5 samples + first sample
            if ($SampleIndex -eq 0 -or ($SampleIndex % 5 -eq 0)) {
                if (-not $ConvCreated) {
                    $ConvCreated = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/api/v1/conversations" -ContentType "application/json" -Body '{"title":"Phase 15 Soak Verification"}' -TimeoutSec 5
                }
                $null = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/v1/conversations?limit=5" -TimeoutSec 5
                $null = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/v1/tools?limit=10" -TimeoutSec 5
                $null = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/v1/schedules?limit=5" -TimeoutSec 5
            }

            if (-not $HealthOk -or -not $IntegrityOk -or -not $WsOk) {
                $SampleError = "Health=$HealthOk Integrity=$IntegrityOk WS=$WsOk"
                $Failures += "Sample $SampleIndex (${ElapsedSeconds}s): $SampleError"
            }
        } catch {
            $SampleError = $_.Exception.Message -replace '[\r\n,"]+', ' '
            $Failures += "Sample $SampleIndex (${ElapsedSeconds}s): $SampleError"
        }

        $RowObj = [PSCustomObject]@{
            timestamp_utc          = $NowUtc.ToString("o")
            elapsed_seconds        = $ElapsedSeconds
            health_ok              = $HealthOk
            integrity_ok           = $IntegrityOk
            ws_ok                  = $WsOk
            latency_ms             = $LatencyMs
            electron_rss_mb        = $ElectronRssMb
            electron_cpu_seconds   = $ElectronCpuSec
            electron_process_count = $ElectronProcCount
            backend_rss_mb         = $BackendRssMb
            backend_cpu_seconds    = $BackendCpuSec
            backend_process_count  = $BackendProcCount
            backend_handles        = $BackendHandles
            backend_threads        = $BackendThreads
            db_size_bytes          = $DbSizeBytes
            error                  = $SampleError
        }
        $Samples += $RowObj
        "$($RowObj.timestamp_utc),$ElapsedSeconds,$HealthOk,$IntegrityOk,$WsOk,$LatencyMs,$ElectronRssMb,$ElectronCpuSec,$ElectronProcCount,$BackendRssMb,$BackendCpuSec,$BackendProcCount,$BackendHandles,$BackendThreads,$DbSizeBytes,`"$SampleError`"" | Add-Content -Path $CsvPath -Encoding UTF8

        $SampleIndex += 1
        Write-Host ("[{0}] elapsed={1}s health={2} integrity={3} ws={4} latency={5}ms electronRss={6}MB backendRss={7}MB dbBytes={8}" -f $RowObj.timestamp_utc, $ElapsedSeconds, $HealthOk, $IntegrityOk, $WsOk, $LatencyMs, $ElectronRssMb, $BackendRssMb, $DbSizeBytes)

        if ([DateTime]::UtcNow -ge $TargetEndTime) {
            break
        }
        Start-Sleep -Seconds $IntervalSeconds
    }
}
catch {
    $Failures += ("Fatal soak error: " + $_.Exception.Message)
    throw
}
finally {
    Write-Host "==> Shutting down isolated soak processes..." -ForegroundColor Cyan
    if ($ElectronProc -and -not $ElectronProc.HasExited) {
        $null = $ElectronProc.CloseMainWindow()
        if (-not $ElectronProc.WaitForExit(10000)) {
            $Failures += "Electron failed to exit within 10s after CloseMainWindow."
            Stop-Process -Id $ElectronProc.Id -Force -ErrorAction SilentlyContinue
        }
    }
    if ($BackendProc -and -not $BackendProc.HasExited) {
        if ($BackendOnly) {
            Stop-Process -Id $BackendProc.Id -Force -ErrorAction SilentlyContinue
            $BackendProc.WaitForExit(5000) | Out-Null
        } else {
            if (-not $BackendProc.WaitForExit(5000)) {
                $Failures += "Child pab-backend.exe remained running (>5s) after Electron exit."
                Stop-Process -Id $BackendProc.Id -Force -ErrorAction SilentlyContinue
            }
        }
    }

    if ($OriginalAppData) { $env:APPDATA = $OriginalAppData } else { Remove-Item Env:APPDATA -ErrorAction SilentlyContinue }
    if ($OriginalLocalAppData) { $env:LOCALAPPDATA = $OriginalLocalAppData } else { Remove-Item Env:LOCALAPPDATA -ErrorAction SilentlyContinue }
    if ($OriginalStorageDir) { $env:STORAGE_DIR = $OriginalStorageDir } else { Remove-Item Env:STORAGE_DIR -ErrorAction SilentlyContinue }
    if ($OriginalBackendBaseUrl) { $env:BACKEND_BASE_URL = $OriginalBackendBaseUrl } else { Remove-Item Env:BACKEND_BASE_URL -ErrorAction SilentlyContinue }
    if ($OriginalAutoStart) { $env:ELECTRON_AUTO_START_BACKEND = $OriginalAutoStart } else { Remove-Item Env:ELECTRON_AUTO_START_BACKEND -ErrorAction SilentlyContinue }
    if ($OriginalRunAsNode) { $env:ELECTRON_RUN_AS_NODE = $OriginalRunAsNode } else { Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue }

    $EndTime = [DateTime]::UtcNow
    $ActualSeconds = [math]::Round(($EndTime - $StartTime).TotalSeconds, 1)
    $BackendRssValues = @($Samples | ForEach-Object { $_.backend_rss_mb } | Where-Object { $_ -gt 0 })
    $ElectronRssValues = @($Samples | ForEach-Object { $_.electron_rss_mb } | Where-Object { $_ -gt 0 })
    $Verdict = if ($Samples.Count -gt 0 -and $ActualSeconds -ge ($DurationMinutes * 60 - 5) -and $DurationMinutes -ge 120 -and $Failures.Count -eq 0 -and $CrashOrRestartEvents.Count -eq 0) {
        "PASS"
    } elseif ($Samples.Count -gt 0 -and $Failures.Count -eq 0 -and $CrashOrRestartEvents.Count -eq 0) {
        "PARTIAL_SHORT_SOAK"
    } else {
        "FAIL"
    }

    $Summary = [ordered]@{
        mode                     = if ($BackendOnly) { "backend_only" } else { "packaged_electron_and_backend" }
        started_at_utc           = $StartTime.ToString("o")
        ended_at_utc             = $EndTime.ToString("o")
        target_duration_minutes  = $DurationMinutes
        actual_duration_seconds  = $ActualSeconds
        sample_count             = $Samples.Count
        initial_electron_pid     = $InitialElectronPid
        initial_backend_pid      = $InitialBackendPid
        backend_rss_mb_min       = if ($BackendRssValues.Count) { ($BackendRssValues | Measure-Object -Minimum).Minimum } else { 0 }
        backend_rss_mb_max       = if ($BackendRssValues.Count) { ($BackendRssValues | Measure-Object -Maximum).Maximum } else { 0 }
        electron_rss_mb_min      = if ($ElectronRssValues.Count) { ($ElectronRssValues | Measure-Object -Minimum).Minimum } else { 0 }
        electron_rss_mb_max      = if ($ElectronRssValues.Count) { ($ElectronRssValues | Measure-Object -Maximum).Maximum } else { 0 }
        crash_or_restart_events  = $CrashOrRestartEvents
        failures                 = $Failures
        verdict                  = $Verdict
        csv_path                 = $CsvPath
    }
    $Summary | ConvertTo-Json -Depth 5 | Set-Content -Path $JsonPath -Encoding UTF8
    Write-Host ("==> Soak summary written to {0} (Verdict={1}, ActualSeconds={2}, Failures={3})" -f $JsonPath, $Verdict, $ActualSeconds, $Failures.Count) -ForegroundColor Cyan
}
