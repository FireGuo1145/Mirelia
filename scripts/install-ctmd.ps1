# Mirelia CTMD (Compiler & Target Manager Distribution) Installer for Windows (x86_64 & ARM64)
# Usage (PowerShell):
#   irm https://raw.githubusercontent.com/FireGuo1145/Mirelia/main/scripts/install-ctmd.ps1 | iex
# Options:
#   $env:CTMD_HOME = "C:\path"      Install root (default: $HOME\.mirelia)
#   $env:CTMD_VERSION = "<tag>"     Specific release tag (default: latest)
#   $env:CTMD_NO_TOOLCHAIN = "1"    Install ctmd only without downloading the default toolchain

$ErrorActionPreference = "Stop"

$Repo = "FireGuo1145/Mirelia"
$CtmdHome = if ($env:CTMD_HOME) { $env:CTMD_HOME } else { Join-Path $HOME ".mirelia" }
$BinDir = Join-Path $CtmdHome "bin"

$Arch = $env:PROCESSOR_ARCHITECTURE
switch -Wildcard ($Arch) {
    "AMD64" { $Target = "x86_64-windows" }
    "ARM64" { $Target = "aarch64-windows" }
    default { throw "Unsupported Windows architecture: $Arch" }
}

if ($env:CTMD_VERSION) {
    $Tag = $env:CTMD_VERSION
} else {
    Write-Host "[ctmd-install] Resolving latest Mirelia release..." -ForegroundColor Cyan
    $Html = (Invoke-WebRequest -UseBasicParsing "https://github.com/$Repo/releases").Content
    if ($Html -match '/releases/tag/(dev-[^"<>/?]+)') {
        $Tag = $Matches[1]
    } elseif ($Html -match '/releases/tag/([^"<>/?]+)') {
        $Tag = $Matches[1]
    } else {
        throw "Could not resolve release tag from GitHub."
    }
}

New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
$OutExe = Join-Path $BinDir "ctmd.exe"
$Url = "https://github.com/$Repo/releases/download/$Tag/ctmd-$Target.exe"

Write-Host "[ctmd-install] Downloading ctmd ($Tag) for $Target..." -ForegroundColor Cyan
Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $OutExe

Write-Host "[ctmd-install] Installed ctmd -> $OutExe" -ForegroundColor Green
& $OutExe --version

# Add $BinDir to User PATH if not already present
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $UserPath) { $UserPath = "" }
if ($UserPath -notlike "*$BinDir*") {
    $NewPath = if ($UserPath) { "$UserPath;$BinDir" } else { $BinDir }
    [Environment]::SetEnvironmentVariable("Path", $NewPath, "User")
    $env:Path = "$env:Path;$BinDir"
    Write-Host "[ctmd-install] Added $BinDir to User PATH." -ForegroundColor Green
}

if ($env:CTMD_NO_TOOLCHAIN -ne "1") {
    Write-Host ""
    Write-Host "[ctmd-install] Installing default Mirelia toolchain ($Tag)..." -ForegroundColor Cyan
    $env:CTMD_HOME = $CtmdHome
    & $OutExe install $Tag
}

Write-Host ""
Write-Host "Mirelia is installed! Restart your terminal or run 'ctmd show' to get started." -ForegroundColor Green
