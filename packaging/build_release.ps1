# FinanceTracker — Automated Release Build Script (PyInstaller + Inno Setup + SHA-256)
# Run from project root: powershell -ExecutionPolicy Bypass -File packaging\build_release.ps1

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

# 1. Read APP_VERSION from single source of truth (config/version.py)
$Version = (py -c "from config.version import APP_VERSION; print(APP_VERSION)").Trim()
if (-not $Version) {
    throw "config/version.py dosyasindan APP_VERSION okunamadi."
}
Write-Host "Building FinanceTracker v$Version ..." -ForegroundColor Cyan

# 2. Build FinanceTracker.exe with PyInstaller (onedir mode for fast startup)
py -m PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --name "FinanceTracker" `
    --icon "finance_tracker\assets\financetracker.ico" `
    --add-data "finance_tracker\assets;finance_tracker\assets" `
    "main.py"

if ($LASTEXITCODE -ne 0) { throw "PyInstaller build basarisiz oldu." }

# 3. Compile Inno Setup Installer
$IsccCandidates = @(
    "C:\Program Files\Inno Setup 7\ISCC.exe",
    "${env:ProgramFiles}\Inno Setup 7\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
    "ISCC.exe"
)
$Iscc = $IsccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Iscc) {
    $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($cmd) { $Iscc = $cmd.Source }
}
if (-not $Iscc) {
    throw "Inno Setup 6 (ISCC.exe) bulunamadi. https://jrsoftware.org/isinfo.php adresinden kurun."
}

& $Iscc "/DMyAppVersion=$Version" "packaging\FinanceTracker.iss"
if ($LASTEXITCODE -ne 0) { throw "Inno Setup derlemesi basarisiz oldu." }

# 4. Generate SHA-256 checksum file alongside installer
$SetupName = "FinanceTracker_Setup_v$Version.exe"
$SetupPath = Join-Path $ProjectRoot "dist\installer\$SetupName"
$ShaPath = "$SetupPath.sha256"

$Hash = (Get-FileHash -Path $SetupPath -Algorithm SHA256).Hash.ToLower()
"$Hash  $SetupName" | Set-Content -Path $ShaPath -Encoding ASCII

Write-Host ""
Write-Host "Release hazir!" -ForegroundColor Green
Write-Host "  Installer : $SetupPath"
Write-Host "  SHA-256   : $ShaPath ($Hash)"
