#requires -Version 5.1
<#
.SYNOPSIS
    Builds the Windows desktop client and server installers for Siri Samadhi.

.DESCRIPTION
    Steps:
      1. Generates the application icons.
      2. Builds the React frontend with the same-origin production config.
      3. Builds the PyInstaller client and server executables.
      4. Compiles the Inno Setup installers.

    Prerequisites on the build machine (Windows 10/11 x64):
      - Python 3.12 (64-bit) with the backend requirements installed
      - Node.js 20+ and npm
      - Inno Setup 6 (ISCC.exe), by default in
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"

    Usage:
        powershell -ExecutionPolicy Bypass -File installer\build_windows.ps1
#>

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$BuildDir = Join-Path $RepoRoot "build"
$DistDir = Join-Path $RepoRoot "dist"
$InstallerOut = Join-Path $DistDir "installers"
$PyInstallerWork = Join-Path $BuildDir "pyinstaller"
$BuildVenv = Join-Path $BuildDir "build-venv"

function Write-Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments
    )
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed ($LASTEXITCODE): $FilePath $($Arguments -join ' ')"
    }
}

$Iscc = $env:ISCC_PATH
if (-not $Iscc) {
    $candidates = @(
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )
    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) { $Iscc = $candidate; break }
    }
}
if (-not $Iscc -or -not (Test-Path $Iscc)) {
    throw "Inno Setup 6 (ISCC.exe) was not found. Install it from https://jrsoftware.org/isinfo.php or set ISCC_PATH."
}

$Python = $env:SIRI_BUILD_PYTHON
if (-not $Python) { $Python = "python" }

Write-Step "Generating application icons"
Invoke-Checked $Python (Join-Path $PSScriptRoot "make_icon.py")

Write-Step "Building frontend (production, same-origin API)"
Push-Location $FrontendDir
try {
    if (Test-Path "package-lock.json") {
        Invoke-Checked npm ci
    } else {
        Invoke-Checked npm install
    }
    Invoke-Checked npm run build
} finally {
    Pop-Location
}

Write-Step "Preparing build Python environment"
if (-not (Test-Path (Join-Path $BuildVenv "Scripts\python.exe"))) {
    Invoke-Checked $Python -m venv $BuildVenv
}
$BuildPython = Join-Path $BuildVenv "Scripts\python.exe"
Invoke-Checked $BuildPython -m pip install --upgrade pip
Invoke-Checked $BuildPython -m pip install -r (Join-Path $BackendDir "requirements.txt")
Invoke-Checked $BuildPython -m pip install "pyinstaller>=6.10" "pyinstaller-hooks-contrib" "pywebview>=5.3,<7"

Write-Step "Building desktop client executable (PyInstaller)"
Invoke-Checked $BuildPython -m PyInstaller --noconfirm --clean `
    --distpath $DistDir --workpath $PyInstallerWork `
    (Join-Path $PSScriptRoot "client.spec")

Write-Step "Building server executable (PyInstaller)"
Invoke-Checked $BuildPython -m PyInstaller --noconfirm --clean `
    --distpath $DistDir --workpath $PyInstallerWork `
    (Join-Path $PSScriptRoot "server.spec")

New-Item -ItemType Directory -Force -Path $InstallerOut | Out-Null

Write-Step "Compiling client installer (Inno Setup)"
Invoke-Checked $Iscc `
    "/DAppSourceDir=$DistDir\SiriSamadhiClient" `
    "/DAppOutputDir=$InstallerOut" `
    (Join-Path $PSScriptRoot "client.iss")

Write-Step "Compiling server installer (Inno Setup)"
Invoke-Checked $Iscc `
    "/DAppSourceDir=$DistDir\SiriSamadhiServer" `
    "/DAppOutputDir=$InstallerOut" `
    (Join-Path $PSScriptRoot "server.iss")

Write-Step "Done"
Write-Host "Installers written to: $InstallerOut" -ForegroundColor Green
Get-ChildItem $InstallerOut -Filter "*.exe" | ForEach-Object {
    Write-Host ("  {0} ({1:N1} MB)" -f $_.Name, ($_.Length / 1MB))
}
