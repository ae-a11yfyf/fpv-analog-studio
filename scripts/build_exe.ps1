# Construit dist\FPVAnalogStudio\FPVAnalogStudio.exe (PyInstaller, mode dossier) et y copie tools\.
# Usage : powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $root

if (-not (Test-Path ".venv\Scripts\python.exe")) { & (Join-Path $PSScriptRoot "setup.ps1") }
if (-not (Test-Path "tools\ffmpeg\bin\ffmpeg.exe")) { & (Join-Path $PSScriptRoot "get_ffmpeg.ps1") }

Write-Host "Tests unitaires ..."
& ".venv\Scripts\python.exe" -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Les tests echouent : build annule." }

Write-Host "PyInstaller ..."
& ".venv\Scripts\python.exe" -m PyInstaller fpv_studio.spec --noconfirm --clean
if ($LASTEXITCODE -ne 0) { throw "PyInstaller a echoue." }

$target = "dist\FPVAnalogStudio\tools"
New-Item -ItemType Directory -Force -Path $target | Out-Null
foreach ($tool in @("ffmpeg", "tesseract", "rife")) {
    if (Test-Path "tools\$tool") {
        Copy-Item "tools\$tool" $target -Recurse -Force
        Write-Host "  + tools\$tool"
    }
}
Write-Host ""
Write-Host "Termine : dist\FPVAnalogStudio\FPVAnalogStudio.exe"
Write-Host "Distribuez le dossier dist\FPVAnalogStudio complet (zip)."
