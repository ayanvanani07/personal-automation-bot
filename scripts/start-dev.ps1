[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$DesktopDir = Join-Path $RepoRoot "desktop"
$LogsDir = Join-Path $RepoRoot "storage\logs"
$PidFile = Join-Path $RepoRoot ".dev-pids.json"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$EnvFile = Join-Path $BackendDir ".env"
$EnvExample = Join-Path $BackendDir ".env.example"

if (-not (Test-Path $VenvPython)) {
    throw "backend\.venv not found. Run .\scripts\setup.ps1 first."
}
if (-not (Test-Path (Join-Path $DesktopDir "node_modules"))) {
    throw "desktop\node_modules not found. Run .\scripts\setup.ps1 first."
}
if ((-not (Test-Path $EnvFile)) -and (Test-Path $EnvExample)) {
    Copy-Item -Path $EnvExample -Destination $EnvFile
}
if (-not (Test-Path $LogsDir)) {
    New-Item -ItemType Directory -Path $LogsDir -Force | Out-Null
}
if (Test-Path $PidFile) {
    Write-Host "==> Stopping previous dev processes..." -ForegroundColor Yellow
    & (Join-Path $PSScriptRoot "stop-dev.ps1")
}

Write-Host "==> Starting FastAPI backend on http://127.0.0.1:8000..." -ForegroundColor Cyan
$BackendProc = Start-Process -FilePath $VenvPython `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" `
    -WorkingDirectory $BackendDir `
    -RedirectStandardOutput (Join-Path $LogsDir "dev-backend.out.log") `
    -RedirectStandardError (Join-Path $LogsDir "dev-backend.err.log") `
    -WindowStyle Hidden `
    -PassThru

$Healthy = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    if ($BackendProc.HasExited) {
        throw "Backend exited prematurely. Check storage\logs\dev-backend.err.log"
    }
    try {
        $Response = Invoke-WebRequest -Uri "http://127.0.0.1:8000/api/v1/health" -UseBasicParsing -TimeoutSec 2
        if ($Response.StatusCode -eq 200) {
            $Healthy = $true
            break
        }
    }
    catch {
        # Keep polling until timeout
    }
}

if (-not $Healthy) {
    & taskkill /PID $BackendProc.Id /T /F | Out-Null
    throw "Backend health check timed out on http://127.0.0.1:8000/api/v1/health"
}

Write-Host "==> FastAPI backend is healthy. Starting Electron + Vite desktop..." -ForegroundColor Cyan
Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
$DesktopProc = Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev" `
    -WorkingDirectory $DesktopDir `
    -RedirectStandardOutput (Join-Path $LogsDir "dev-desktop.out.log") `
    -RedirectStandardError (Join-Path $LogsDir "dev-desktop.err.log") `
    -WindowStyle Hidden `
    -PassThru

$PidState = @{
    backendPid = $BackendProc.Id
    desktopPid = $DesktopProc.Id
    startedAt  = (Get-Date).ToString("o")
}
$PidState | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

Write-Host "==> Development environment started (Backend PID: $($BackendProc.Id), Desktop PID: $($DesktopProc.Id))." -ForegroundColor Green
Write-Host "    Run .\scripts\stop-dev.ps1 to stop all development processes." -ForegroundColor Gray
