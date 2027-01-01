[CmdletBinding()]
param(
    [switch]$Package
)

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
    if ($Package) {
        Write-Host "==> Packaging standalone Python backend with PyInstaller..." -ForegroundColor Cyan
        & $VenvPython -m PyInstaller --clean --noconfirm backend.spec
        if ($LASTEXITCODE -ne 0) {
            throw "PyInstaller backend packaging failed."
        }
        $leaked = Get-ChildItem (Join-Path $BackendDir "dist\pab-backend") -Recurse -Include ".env", "*.db", "*.vault"
        if ($leaked) {
            throw "Forbidden secret or database artifact detected inside PyInstaller output."
        }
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
    if ($Package) {
        $ElectronDistExe = Join-Path $DesktopDir "node_modules\electron\dist\electron.exe"
        if (-not (Test-Path $ElectronDistExe)) {
            Write-Host "==> Installing Electron binary distribution..." -ForegroundColor Yellow
            node node_modules/electron/install.js
            if ($LASTEXITCODE -ne 0) {
                throw "Failed to install Electron binary distribution."
            }
        }
        Write-Host "==> Generating Windows NSIS installer via electron-builder..." -ForegroundColor Cyan
        npx electron-builder --win nsis --publish never
        if ($LASTEXITCODE -ne 0) {
            throw "Electron Builder NSIS packaging failed."
        }
    }
}
finally {
    Pop-Location
}

Write-Host "==> Build completed successfully." -ForegroundColor Green
