# Telecharge un FFmpeg complet (build GPL BtbN : x264, cas, scdet, idet, NVENC, QSV, AMF) dans tools/ffmpeg.
# Le build "latest" change chaque jour : son empreinte ne peut pas etre figee (source officielle HTTPS).
param([string]$Dest = (Join-Path $PSScriptRoot "..\tools\ffmpeg"))
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$url = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
$zip = Join-Path $env:TEMP "fpv-ffmpeg.zip"
$extract = Join-Path $env:TEMP "fpv-ffmpeg"

Write-Host "Telechargement de FFmpeg depuis $url ..."
Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
if (Test-Path $extract) { Remove-Item $extract -Recurse -Force }
Expand-Archive -Path $zip -DestinationPath $extract
$root = Get-ChildItem $extract -Directory | Select-Object -First 1

New-Item -ItemType Directory -Force -Path $Dest | Out-Null
Copy-Item -Path (Join-Path $root.FullName "bin") -Destination $Dest -Recurse -Force
# Licence GPL d'FFmpeg : redistribuee avec l'application (obligation de la licence).
$license = Join-Path $root.FullName "LICENSE.txt"
if (Test-Path $license) { Copy-Item $license $Dest -Force }
Remove-Item $zip -Force
Remove-Item $extract -Recurse -Force

$exe = Join-Path $Dest "bin\ffmpeg.exe"
& $exe -hide_banner -version | Select-Object -First 1
Write-Host "FFmpeg installe dans $Dest"
