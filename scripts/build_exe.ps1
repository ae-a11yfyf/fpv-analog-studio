# Construit dist\FPVAnalogStudio\FPVAnalogStudio.exe (PyInstaller, mode dossier), y copie les outils
# strictement necessaires (FFmpeg, RIFE v4.6, Real-ESRGAN) et les mentions de licences.
# Options :
#   -NoShortcuts : ne cree pas les raccourcis Bureau / Menu Demarrer (build de publication)
#   -Zip         : cree FPVAnalogStudio-Windows.zip a la racine du projet (pret pour GitHub Releases)
# Usage : powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1 [-NoShortcuts] [-Zip]
param([switch]$NoShortcuts, [switch]$Zip)
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $root

if (-not (Test-Path ".venv\Scripts\python.exe")) { & (Join-Path $PSScriptRoot "setup.ps1") }
if (-not (Test-Path "tools\ffmpeg\bin\ffmpeg.exe")) { & (Join-Path $PSScriptRoot "get_ffmpeg.ps1") }
if (-not (Test-Path "tools\rife\rife-ncnn-vulkan.exe")) { & (Join-Path $PSScriptRoot "get_ai_tools.ps1") }

Write-Host "Tests (unitaires, integration, interface) ..."
& ".venv\Scripts\python.exe" -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Les tests echouent : build annule." }

Write-Host "PyInstaller ..."
& ".venv\Scripts\python.exe" -m PyInstaller fpv_studio.spec --noconfirm --clean
if ($LASTEXITCODE -ne 0) { throw "PyInstaller a echoue." }

$app = "dist\FPVAnalogStudio"
$target = Join-Path $app "tools"
New-Item -ItemType Directory -Force -Path $target | Out-Null

function Copy-Selection([string]$Source, [string]$Destination, [string[]]$Items) {
    if (-not (Test-Path $Source)) { return }
    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    foreach ($item in $Items) {
        $path = Join-Path $Source $item
        if (Test-Path $path) { Copy-Item $path $Destination -Recurse -Force }
    }
    Write-Host "  + $Destination"
}

# Uniquement ce que l'application utilise (ffplay, anciens modeles RIFE et demos exclus).
Copy-Selection "tools\ffmpeg\bin" "$target\ffmpeg\bin" @("ffmpeg.exe", "ffprobe.exe")
Copy-Selection "tools\ffmpeg" "$target\ffmpeg" @("LICENSE.txt")
Copy-Selection "tools\rife" "$target\rife" @("rife-ncnn-vulkan.exe", "vcomp140.dll", "LICENSE", "rife-v4.6")
Copy-Selection "tools\realesrgan" "$target\realesrgan" @("realesrgan-ncnn-vulkan.exe", "vcomp140.dll", "models")
Copy-Selection "tools\tesseract" "$target\tesseract" @("*")
Copy-Item "README.md", "LICENSE", "THIRD_PARTY_NOTICES.md" $app -Force

$exe = Join-Path $app "FPVAnalogStudio.exe"
if (-not (Test-Path $exe)) { throw "Executable introuvable apres compilation : $exe" }
if ($NoShortcuts) {
    Write-Host "Raccourcis ignores (-NoShortcuts)."
} else {
    Write-Host "Creation des raccourcis Bureau + Menu Demarrer ..."
    & (Join-Path $PSScriptRoot "create_shortcuts.ps1") -Target $exe
}

if ($Zip) {
    $archive = "FPVAnalogStudio-Windows.zip"
    if (Test-Path $archive) { Remove-Item $archive -Force }
    Write-Host "Compression de $app vers $archive ..."
    # tar (bsdtar, integre a Windows 10+) : bien plus rapide que Compress-Archive sur ~700 Mo.
    tar.exe -a -c -f $archive -C dist FPVAnalogStudio
    if ($LASTEXITCODE -ne 0) { throw "Compression echouee." }
    $size = [math]::Round((Get-Item $archive).Length / 1MB)
    Write-Host "Archive prete : $archive ($size Mo)"
}

Write-Host ""
Write-Host "Termine : $exe"
