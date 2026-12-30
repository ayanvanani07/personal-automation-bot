[CmdletBinding()]
param(
    [int]$NormalRestarts = 10,
    [int]$BackendRestarts = 5,
    [int]$CrashRecoveries = 3,
    [int]$SustainedSeconds = 60,
    [switch]$TestInstaller
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendExe = Join-Path $RepoRoot "backend\dist\pab-backend\pab-backend.exe"
$InstallerExe = Join-Path $RepoRoot "desktop\release\Personal-Automation-Bot-Setup.exe"
$VenvPython = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"

if (-not (Test-Path $BackendExe)) {
    throw "Packaged backend executable not found at $BackendExe"
}

function Get-FreeLoopbackPort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = $listener.LocalEndpoint.Port
    $listener.Stop()
    return $port
}

function Start-IsolatedBackend {
    param([string]$StorageDir, [int]$Port, [string]$ExePath = $BackendExe)
    $env:STORAGE_DIR = $StorageDir
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $proc = Start-Process -FilePath $ExePath -ArgumentList "--host","127.0.0.1","--port","$Port" -PassThru -WindowStyle Hidden
    $deadline = [DateTime]::UtcNow.AddSeconds(25)
    $ready = $false
    while ([DateTime]::UtcNow -lt $deadline) {
        if ($proc.HasExited) {
            throw "Backend exited prematurely with code $($proc.ExitCode)"
        }
        try {
            $res = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/v1/health" -TimeoutSec 2
            if ($res.status -eq "ok") {
                $ready = $true
                break
            }
        } catch {}
        Start-Sleep -Milliseconds 150
    }
    $sw.Stop()
    if (-not $ready) {
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        throw "Backend failed health readiness within 25s on port $Port"
    }
    return @{ Process = $proc; Port = $Port; ReadinessMs = [math]::Round($sw.Elapsed.TotalMilliseconds, 1) }
}

$tmpRoot = Join-Path $env:TEMP ("pab_rc_val_" + [guid]::NewGuid().ToString("N"))
$storageDir = Join-Path $tmpRoot "storage"
New-Item -ItemType Directory -Path $storageDir -Force | Out-Null

try {
    Write-Host "==> 1. Measuring Cold First-Launch Backend Initialization..." -ForegroundColor Cyan
    $coldPort = Get-FreeLoopbackPort
    $cold = Start-IsolatedBackend -StorageDir $storageDir -Port $coldPort
    $coldProc = $cold.Process
    $coldRssMb = [math]::Round((Get-Process -Id $coldProc.Id).WorkingSet64 / 1MB, 2)
    $diag = Invoke-RestMethod -Uri "http://127.0.0.1:$coldPort/api/v1/system/diagnostics"
    $conv = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$coldPort/api/v1/conversations" -ContentType "application/json" -Body '{"title":"RC Restart Persistence Thread"}'
    $bkp = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$coldPort/api/v1/system/backups"
    Stop-Process -Id $coldProc.Id -Force
    $coldProc.WaitForExit(5000) | Out-Null
    Write-Host ("ColdBootMs=$($cold.ReadinessMs) ColdRssMB=$coldRssMb Version=$($diag.version) Alembic=$($diag.database.alembic_current) Backup=$($bkp.filename)")

    Write-Host "==> 2. Running $NormalRestarts Normal Restart Cycles..." -ForegroundColor Cyan
    $normalTimes = @()
    for ($i = 1; $i -le $NormalRestarts; $i++) {
        $p = Get-FreeLoopbackPort
        $run = Start-IsolatedBackend -StorageDir $storageDir -Port $p
        $normalTimes += $run.ReadinessMs
        $convs = Invoke-RestMethod -Uri "http://127.0.0.1:$p/api/v1/conversations"
        if (-not ($convs.items | Where-Object { $_.id -eq $conv.id })) {
            throw "Persisted conversation vanished during restart cycle $i"
        }
        Stop-Process -Id $run.Process.Id -Force
        $run.Process.WaitForExit(5000) | Out-Null
    }
    $avgNormal = [math]::Round(($normalTimes | Measure-Object -Average).Average, 1)
    $maxNormal = [math]::Round(($normalTimes | Measure-Object -Maximum).Maximum, 1)
    Write-Host ("NormalRestarts=$NormalRestarts AvgMs=$avgNormal MaxMs=$maxNormal Orphans=" + (@(Get-Process pab-backend -ErrorAction SilentlyContinue).Count))

    Write-Host "==> 3. Running $BackendRestarts Backend Restarts + $CrashRecoveries Crash Recoveries..." -ForegroundColor Cyan
    $restartTimes = @()
    for ($b = 1; $b -le $BackendRestarts; $b++) {
        $bp = Get-FreeLoopbackPort
        $brun = Start-IsolatedBackend -StorageDir $storageDir -Port $bp
        $restartTimes += $brun.ReadinessMs
        Stop-Process -Id $brun.Process.Id -Force
        $brun.Process.WaitForExit(5000) | Out-Null
    }
    $avgBackendRestart = [math]::Round(($restartTimes | Measure-Object -Average).Average, 1)

    $crashTimes = @()
    for ($j = 1; $j -le $CrashRecoveries; $j++) {
        $p = Get-FreeLoopbackPort
        $run = Start-IsolatedBackend -StorageDir $storageDir -Port $p
        # Simulate sudden forced termination mid-session
        Stop-Process -Id $run.Process.Id -Force
        $run.Process.WaitForExit(5000) | Out-Null
        Start-Sleep -Milliseconds 200
        $p2 = Get-FreeLoopbackPort
        $rec = Start-IsolatedBackend -StorageDir $storageDir -Port $p2
        $crashTimes += $rec.ReadinessMs
        $d2 = Invoke-RestMethod -Uri "http://127.0.0.1:$p2/api/v1/system/diagnostics"
        if (-not $d2.database.integrity_ok) {
            throw "SQLite integrity failed after crash recovery #$j"
        }
        Stop-Process -Id $rec.Process.Id -Force
        $rec.Process.WaitForExit(5000) | Out-Null
    }
    $avgCrash = [math]::Round(($crashTimes | Measure-Object -Average).Average, 1)
    Write-Host ("BackendRestarts=$BackendRestarts AvgBackendRestartMs=$avgBackendRestart CrashRecoveries=$CrashRecoveries AvgRecoveryMs=$avgCrash DbIntegrityOk=True")

    Write-Host "==> 4. Running Sustained Stability Session ($SustainedSeconds seconds)..." -ForegroundColor Cyan
    $soakPort = Get-FreeLoopbackPort
    $soak = Start-IsolatedBackend -StorageDir $storageDir -Port $soakPort
    $soakProc = $soak.Process
    $startRss = [math]::Round((Get-Process -Id $soakProc.Id).WorkingSet64 / 1MB, 2)
    $startDbSize = (Get-Item (Join-Path $storageDir "database\personal_automation_bot.db")).Length
    $soakScript = @"
import json, time
from urllib.request import urlopen
import asyncio, websockets
async def main():
    end = time.monotonic() + $SustainedSeconds
    calls = 0
    ws_pings = 0
    async with websockets.connect('ws://127.0.0.1:$soakPort/ws') as ws:
        hello = await ws.recv()
        while time.monotonic() < end:
            with urlopen('http://127.0.0.1:$soakPort/api/v1/system/diagnostics', timeout=5) as r:
                assert r.status == 200
            calls += 1
            await ws.send('ping')
            ws_pings += 1
            await asyncio.sleep(2.0)
    print(json.dumps({'api_calls': calls, 'ws_pings': ws_pings}))
asyncio.run(main())
"@
    $soakRes = & $VenvPython -c $soakScript
    $endRss = [math]::Round((Get-Process -Id $soakProc.Id).WorkingSet64 / 1MB, 2)
    $endDbSize = (Get-Item (Join-Path $storageDir "database\personal_automation_bot.db")).Length
    Stop-Process -Id $soakProc.Id -Force
    $soakProc.WaitForExit(5000) | Out-Null
    Write-Host ("SustainedSeconds=$SustainedSeconds StartRssMB=$startRss EndRssMB=$endRss StartDbBytes=$startDbSize EndDbBytes=$endDbSize Stats=$soakRes")

    if ($TestInstaller) {
        if (-not (Test-Path $InstallerExe)) {
            throw "Installer not found at $InstallerExe"
        }
        Write-Host "==> 5. Running Live Windows NSIS Installer & Uninstaller Verification..." -ForegroundColor Cyan
        $existedAppData = Test-Path "$env:APPDATA\Personal Automation Bot"
        $installTarget = Join-Path $env:LOCALAPPDATA "Programs\PAB-Phase14-Validation"
        $instProc = Start-Process -FilePath $InstallerExe -ArgumentList "/S","/D=$installTarget" -Wait -PassThru
        if ($instProc.ExitCode -ne 0) {
            throw "NSIS installer exited with code $($instProc.ExitCode)"
        }
        $installedApp = Join-Path $installTarget "Personal Automation Bot.exe"
        $installedBackend = Join-Path $installTarget "resources\backend\pab-backend.exe"
        $uninstaller = Join-Path $installTarget "Uninstall Personal Automation Bot.exe"
        $startMenuLink = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Personal Automation Bot.lnk"
        $desktopLink = Join-Path ([Environment]::GetFolderPath("Desktop")) "Personal Automation Bot.lnk"

        if (-not (Test-Path $installedApp) -or -not (Test-Path $installedBackend) -or -not (Test-Path $uninstaller)) {
            throw "Missing installed binaries in $installTarget"
        }
        $uninstReg = Get-ChildItem "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall" -ErrorAction SilentlyContinue | Where-Object { $_.GetValue("DisplayName") -like "*Personal Automation Bot*" }
        Write-Host ("InstalledApp=$installedApp StartMenuLink=$(Test-Path $startMenuLink) DesktopLink=$(Test-Path $desktopLink) RegVersion=$($uninstReg.GetValue('DisplayVersion'))")

        # Boot installed backend once targeting %APPDATA%\Personal Automation Bot\storage and verify backup retention across uninstall
        $realUserStorage = Join-Path $env:APPDATA "Personal Automation Bot\storage"
        $instPort = Get-FreeLoopbackPort
        $instRun = Start-IsolatedBackend -StorageDir $realUserStorage -Port $instPort -ExePath $installedBackend
        $instBkp = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$instPort/api/v1/system/backups"
        Stop-Process -Id $instRun.Process.Id -Force
        $instRun.Process.WaitForExit(5000) | Out-Null

        # Run silent NSIS Uninstaller (NSIS _?=$installTarget makes Uninstall wait cleanly until removal completes)
        $uProc = Start-Process -FilePath $uninstaller -ArgumentList "/S","_?=$installTarget" -Wait -PassThru
        Start-Sleep -Seconds 2
        if (Test-Path $installedApp) {
            throw "Installed executable still present after uninstallation."
        }
        $retainedDb = Test-Path (Join-Path $realUserStorage "database\personal_automation_bot.db")
        $retainedBkp = Test-Path (Join-Path $realUserStorage "backups\$($instBkp.filename)")
        $postStartMenu = Test-Path $startMenuLink
        $postDesktop = Test-Path $desktopLink
        $postReg = Get-ChildItem "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall" -ErrorAction SilentlyContinue | Where-Object { $_.GetValue("DisplayName") -like "*Personal Automation Bot*" }
        Write-Host ("UninstallExit=$($uProc.ExitCode) AppRemoved=True StartMenuRemoved=$(-not $postStartMenu) DesktopRemoved=$(-not $postDesktop) RegRemoved=$(-not $postReg) UserDbRetained=$retainedDb BackupRetained=$retainedBkp")

        # Clean up empty NSIS uninstall wrapper + temporary validation data if it did not exist previously
        Remove-Item -Recurse -Force $installTarget -ErrorAction SilentlyContinue
        if (-not $existedAppData) {
            Remove-Item -Recurse -Force "$env:APPDATA\Personal Automation Bot" -ErrorAction SilentlyContinue
        }
    }
}
finally {
    Remove-Item Env:STORAGE_DIR -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force $tmpRoot -ErrorAction SilentlyContinue
}
