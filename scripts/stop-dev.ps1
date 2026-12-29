[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$PidFile = Join-Path $RepoRoot ".dev-pids.json"

if (-not (Test-Path $PidFile)) {
    Write-Host "==> No tracked development processes found (.dev-pids.json missing)." -ForegroundColor Yellow
    exit 0
}

$PidState = Get-Content -Path $PidFile -Raw | ConvertFrom-Json
$TargetPids = @($PidState.desktopPid, $PidState.backendPid) | Where-Object { $_ -ne $null }

foreach ($TargetPid in $TargetPids) {
    $Existing = Get-Process -Id ([int]$TargetPid) -ErrorAction SilentlyContinue
    if ($Existing) {
        Write-Host "==> Stopping process tree PID $TargetPid ($($Existing.ProcessName))..." -ForegroundColor Yellow
        & taskkill /PID $TargetPid /T /F | Out-Null
    }
}

Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
Write-Host "==> Development processes stopped." -ForegroundColor Green
