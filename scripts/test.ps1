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

Write-Host "==> Running backend pytest suite..." -ForegroundColor Cyan
Push-Location $BackendDir
try {
    & $VenvPython -m pytest
    if ($LASTEXITCODE -ne 0) {
        throw "Backend pytest suite failed."
    }

    Write-Host "==> Running backend ruff linter..." -ForegroundColor Cyan
    & $VenvPython -m ruff check app tests
    if ($LASTEXITCODE -ne 0) {
        throw "Backend ruff check failed."
    }
}
finally {
    Pop-Location
}

Write-Host "==> Running desktop TypeScript, ESLint, and build checks..." -ForegroundColor Cyan
Push-Location $DesktopDir
try {
    npm run typecheck
    if ($LASTEXITCODE -ne 0) {
        throw "Desktop TypeScript check failed."
    }

    npm run lint
    if ($LASTEXITCODE -ne 0) {
        throw "Desktop ESLint check failed."
    }

    npm run build
    if ($LASTEXITCODE -ne 0) {
        throw "Desktop Vite/Electron build failed."
    }
}
finally {
    Pop-Location
}

Write-Host "==> All validation checks passed." -ForegroundColor Green
