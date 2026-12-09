# Cree le raccourci "FPV Analog Studio" sur le Bureau et dans le Menu Demarrer.
# Appele automatiquement par build_exe.ps1 ; utilisable seul :
#   powershell -ExecutionPolicy Bypass -File scripts\create_shortcuts.ps1 -Target dist\FPVAnalogStudio\FPVAnalogStudio.exe
param(
    [Parameter(Mandatory = $true)][string]$Target,
    [string]$Name = "FPV Analog Studio",
    # Bureau reel (gere la redirection OneDrive du dossier Bureau)
    [string]$DesktopDir = [Environment]::GetFolderPath("Desktop"),
    [string]$StartMenuDir = (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs")
)
$ErrorActionPreference = "Stop"

$exe = (Resolve-Path $Target).Path
$shell = New-Object -ComObject WScript.Shell
try {
    foreach ($dir in @($DesktopDir, $StartMenuDir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        $lnkPath = Join-Path $dir "$Name.lnk"
        $lnk = $shell.CreateShortcut($lnkPath)
        $lnk.TargetPath = $exe
        $lnk.WorkingDirectory = Split-Path $exe -Parent
        $lnk.IconLocation = "$exe,0"
        $lnk.Description = "Retour video FPV, DVR et studio post-vol"
        $lnk.Save()
        Write-Host "  + Raccourci : $lnkPath"
    }
}
finally {
    [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($shell)
}
