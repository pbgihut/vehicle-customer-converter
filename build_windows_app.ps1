# Builds Convert Vehicle Data.exe with database + column_map baked in.
# 1. Edit app_bundle/build_config.json (source workbook paths)
# 2. Edit app_bundle/column_map.txt (optional column aliases)
# 3. Run this script on Windows

param(
    [switch]$ForceDb
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

python -m pip install --upgrade pip
python -m pip install -r requirements_vehicle_customer_app.txt pyinstaller

Write-Host "Preparing app_bundle (reference database + column_map.txt)..."
$prepareArgs = @()
if ($ForceDb) { $prepareArgs += "--force-db" }
python prepare_app_bundle.py @prepareArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

python -m PyInstaller --noconfirm --clean vehicle_customer_app.spec

$Exe = Join-Path $Root "dist\Convert Vehicle Data.exe"
if (-not (Test-Path $Exe)) {
    Write-Error "Build failed: $Exe was not created."
}

Copy-Item -Force "CUSTOMER_HOW_TO_USE.txt" (Join-Path $Root "dist\HOW TO USE.txt")

Write-Host ""
Write-Host "SUCCESS. Customer gets ONE file (everything is inside the exe):"
Write-Host "  $Exe"
Write-Host ""
Write-Host "To change bundled column mappings or database, edit app_bundle\ then rebuild."
Write-Host "  app_bundle\column_map.txt"
Write-Host "  app_bundle\build_config.json  -> paths to rebuild database"
Write-Host "Force database rebuild:  .\build_windows_app.ps1 -ForceDb"
