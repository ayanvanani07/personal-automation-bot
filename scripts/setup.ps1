[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$DesktopDir = Join-Path $RepoRoot "desktop"
$StorageDir = Join-Path $RepoRoot "storage"
$VenvDir = Join-Path $BackendDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

Write-Host "==> Setting up Personal Automation Bot workspace..." -ForegroundColor Cyan

# Ensure local storage directories exist
$StorageSubdirs = @(
    "database",
    "logs",
    "artifacts\screenshots",
    "artifacts\downloads",
    "artifacts\reports",
    "browser",
    "backups"
)
foreach ($Subdir in $StorageSubdirs) {
    $TargetDir = Join-Path $StorageDir $Subdir
    if (-not (Test-Path $TargetDir)) {
        New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
    }
}

# Backend virtual environment & dependencies
if (-not (Test-Path $VenvPython)) {
    Write-Host "==> Creating Python virtual environment in backend\.venv..." -ForegroundColor Yellow
    python -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create Python virtual environment."
    }
}

Write-Host "==> Installing Python dependencies..." -ForegroundColor Yellow
& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) {
    throw "Failed to upgrade pip."
}

Push-Location $BackendDir
try {
    & $VenvPython -m pip install -r (Join-Path $BackendDir "requirements-dev.txt")
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install backend dependencies."
    }

    Write-Host "==> Installing Playwright Chromium browser..." -ForegroundColor Yellow
    & $VenvPython -m playwright install chromium --no-progress
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install Playwright Chromium browser."
    }
}
finally {
    Pop-Location
}

# Backend .env initialization
$EnvFile = Join-Path $BackendDir ".env"
$EnvExample = Join-Path $BackendDir ".env.example"
if ((-not (Test-Path $EnvFile)) -and (Test-Path $EnvExample)) {
    Copy-Item -Path $EnvExample -Destination $EnvFile
    Write-Host "==> Created backend\.env from .env.example" -ForegroundColor Green
}

# Desktop npm dependencies
Write-Host "==> Installing desktop Node.js dependencies..." -ForegroundColor Yellow
Push-Location $DesktopDir
try {
    npm install
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install desktop npm dependencies."
    }

    # Electron 45+ removes npm postinstall and installs its binary lazily or via install-electron
    $ElectronDir = Join-Path $DesktopDir "node_modules\electron"
    $ElectronExe = Join-Path $ElectronDir "dist\electron.exe"
    if ((Test-Path $ElectronDir) -and (-not (Test-Path $ElectronExe))) {
        Write-Host "==> Installing Electron binary distribution..." -ForegroundColor Yellow
        node (Join-Path $ElectronDir "install.js")
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "node_modules/electron/install.js returned exit code $LASTEXITCODE; checking local Electron cache..."
        }
    }

    if ((Test-Path $ElectronDir) -and (-not (Test-Path $ElectronExe))) {
        Write-Host "==> Electron binary still missing; checking local Electron cache..." -ForegroundColor Yellow
        $ElectronPkg = Get-Content (Join-Path $ElectronDir "package.json") -Raw | ConvertFrom-Json
        $ElectronVer = $ElectronPkg.version
        $ZipName = "electron-v$ElectronVer-win32-x64.zip"
        $CacheRoot = Join-Path $env:LOCALAPPDATA "electron\Cache"
        $CachedZip = $null
        if (Test-Path $CacheRoot) {
            $CachedZip = Get-ChildItem -Path $CacheRoot -Recurse -Filter $ZipName -File -ErrorAction SilentlyContinue | Select-Object -First 1
        }
        if ($CachedZip) {
            $Checksums = Get-Content (Join-Path $ElectronDir "checksums.json") -Raw | ConvertFrom-Json
            $ExpectedHash = $Checksums.$ZipName
            $ActualHash = (Get-FileHash $CachedZip.FullName -Algorithm SHA256).Hash.ToLower()
            if ($ExpectedHash -and ($ActualHash -ne $ExpectedHash)) {
                throw "Cached Electron zip SHA256 mismatch for $ZipName."
            }
            $DistDir = Join-Path $ElectronDir "dist"
            if (Test-Path $DistDir) {
                Remove-Item $DistDir -Recurse -Force
            }
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            [System.IO.Compression.ZipFile]::ExtractToDirectory($CachedZip.FullName, $DistDir)
            $SrcTypeDef = Join-Path $DistDir "electron.d.ts"
            if (Test-Path $SrcTypeDef) {
                Move-Item -Path $SrcTypeDef -Destination (Join-Path $ElectronDir "electron.d.ts") -Force
            }
            Set-Content -Path (Join-Path $ElectronDir "path.txt") -Value "electron.exe" -NoNewline -Encoding ASCII
            Write-Host "==> Extracted verified Electron v$ElectronVer binary from cache." -ForegroundColor Green
        }
        else {
            Write-Warning "Electron binary was not extracted. Try Node.js 22 LTS or run: node desktop\node_modules\electron\install.js"
        }
    }
}
finally {
    Pop-Location
}

Write-Host "==> Setup complete." -ForegroundColor Green
