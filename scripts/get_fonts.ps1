# Telecharge les polices Inter et JetBrains Mono (licence SIL OFL) dans assets/fonts.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$dest = Join-Path $PSScriptRoot "..\assets\fonts"
New-Item -ItemType Directory -Force -Path $dest | Out-Null

$packages = @(
    @{ Url = "https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip";
       Files = @("Inter-Regular.ttf", "Inter-Medium.ttf", "Inter-SemiBold.ttf", "Inter-Bold.ttf") },
    @{ Url = "https://github.com/JetBrains/JetBrainsMono/releases/download/v2.304/JetBrainsMono-2.304.zip";
       Files = @("JetBrainsMono-Regular.ttf", "JetBrainsMono-Bold.ttf") }
)

foreach ($pkg in $packages) {
    $zip = Join-Path $env:TEMP "fpv-font.zip"
    $extract = Join-Path $env:TEMP "fpv-font"
    Write-Host "Telechargement $($pkg.Url) ..."
    Invoke-WebRequest -Uri $pkg.Url -OutFile $zip -UseBasicParsing
    if (Test-Path $extract) { Remove-Item $extract -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $extract
    foreach ($name in $pkg.Files) {
        $found = Get-ChildItem $extract -Recurse -Filter $name | Select-Object -First 1
        if ($found) { Copy-Item $found.FullName $dest -Force; Write-Host "  + $name" }
        else { Write-Warning "  $name introuvable dans l'archive" }
    }
    Remove-Item $zip -Force
    Remove-Item $extract -Recurse -Force
}
Write-Host "Polices installees dans $dest"
