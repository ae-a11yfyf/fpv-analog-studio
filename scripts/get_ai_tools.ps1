# Telecharge les outils IA GPU (Vulkan, sans CUDA) dans tools\ :
#   - rife-ncnn-vulkan      -> tools\rife       (generation de frames, modele rife-v4.6)
#   - realesrgan-ncnn-vulkan -> tools\realesrgan (super-resolution, optionnel : -SkipRealESRGAN)
param([switch]$SkipRealESRGAN)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$tools = Join-Path $PSScriptRoot "..\tools"

function Install-Tool([string]$Name, [string]$Url, [string]$ExeName, [string]$Sha256) {
    $dest = Join-Path $tools $Name
    if (Test-Path (Join-Path $dest $ExeName)) { Write-Host "$Name deja installe."; return }
    $zip = Join-Path $env:TEMP "fpv-$Name.zip"
    $extract = Join-Path $env:TEMP "fpv-$Name"
    Write-Host "Telechargement de $Name depuis $Url ..."
    Invoke-WebRequest -Uri $Url -OutFile $zip -UseBasicParsing
    # Empreinte figee : un executable modifie en chemin n'est jamais installe ni lance.
    $actual = (Get-FileHash -Path $zip -Algorithm SHA256).Hash.ToLower()
    if ($actual -ne $Sha256) {
        Remove-Item $zip -Force
        throw "Empreinte SHA256 invalide pour $Name (attendu $Sha256, obtenu $actual). Installation annulee."
    }
    if (Test-Path $extract) { Remove-Item $extract -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $extract
    $exe = Get-ChildItem $extract -Recurse -Filter $ExeName | Select-Object -First 1
    if (-not $exe) { throw "$ExeName introuvable dans l'archive $Url" }
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    Copy-Item -Path (Join-Path $exe.Directory.FullName "*") -Destination $dest -Recurse -Force
    Remove-Item $zip -Force
    Remove-Item $extract -Recurse -Force
    Write-Host "$Name installe dans $dest"
}

Install-Tool "rife" "https://github.com/nihui/rife-ncnn-vulkan/releases/download/20221029/rife-ncnn-vulkan-20221029-windows.zip" "rife-ncnn-vulkan.exe" "d8e4d772d26cd8006ef0ad0bc82eb191b53c68677d1ae2f42506d74cbbbea606"
if (-not $SkipRealESRGAN) {
    Install-Tool "realesrgan" "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-windows.zip" "realesrgan-ncnn-vulkan.exe" "abc02804e17982a3be33675e4d471e91ea374e65b70167abc09e31acb412802d"
}
