[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$DesktopDir = Join-Path $RepoRoot "desktop"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    throw "backend\.venv not found. Run .\scripts\setup.ps1 first."
}

Write-Host "==> Verifying backend application import..." -ForegroundColor Cyan
Push-Location $BackendDir
try {
    & $VenvPython -c "from app.main import app; print(app.title)"
    if ($LASTEXITCODE -ne 0) {
        throw "Backend app verification failed."
    }
}
finally {
    Pop-Location
}

Write-Host "==> Building desktop renderer and Electron bundles..." -ForegroundColor Cyan
Push-Location $DesktopDir
try {
    npm run build
    if ($LASTEXITCODE -ne 0) {
        throw "Desktop production build failed."
    }
}
finally {
    Pop-Location
}

Write-Host "==> Build completed successfully." -ForegroundColor Green
