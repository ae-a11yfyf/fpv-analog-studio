# Installation de l'environnement de developpement : venv + dependances + FFmpeg + polices
# + outils IA GPU (RIFE, Real-ESRGAN).
# Usage : powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 [-SkipRealESRGAN]
param([switch]$SkipRealESRGAN)
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $root

if (-not (Test-Path ".venv")) {
    Write-Host "Creation de l'environnement virtuel .venv ..."
    if (Get-Command py -ErrorAction SilentlyContinue) { py -3 -m venv .venv } else { python -m venv .venv }
}
& ".venv\Scripts\python.exe" -m pip install --upgrade pip
& ".venv\Scripts\python.exe" -m pip install -r requirements-dev.txt

if (-not (Test-Path "tools\ffmpeg\bin\ffmpeg.exe")) { & (Join-Path $PSScriptRoot "get_ffmpeg.ps1") }
if (-not (Get-ChildItem "assets\fonts\*.ttf" -ErrorAction SilentlyContinue)) { & (Join-Path $PSScriptRoot "get_fonts.ps1") }
# Generation de frames IA (RIFE) et super-resolution (Real-ESRGAN) : GPU via Vulkan, aucun CUDA requis.
& (Join-Path $PSScriptRoot "get_ai_tools.ps1") -SkipRealESRGAN:$SkipRealESRGAN

Write-Host ""
Write-Host "Pret ! Lancer l'application :  .venv\Scripts\python.exe main.py"
Write-Host "Optionnel (OCR batterie)    :  winget install UB-Mannheim.TesseractOCR"
