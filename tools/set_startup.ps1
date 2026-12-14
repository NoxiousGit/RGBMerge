param([switch]$Disable)
$ErrorActionPreference = 'Stop'
$shortcutPath = Join-Path ([Environment]::GetFolderPath('Startup')) 'RGBMerge Portable.lnk'
if ($Disable) {
    if (Test-Path -LiteralPath $shortcutPath) { Remove-Item -LiteralPath $shortcutPath }
    return
}
$legacy = Join-Path ([Environment]::GetFolderPath('Startup')) 'NoxxRGB Portable.lnk'
if (Test-Path -LiteralPath $legacy) {
    throw 'Disable the old NoxxRGB startup shortcut first with its set_startup.ps1 -Disable.'
}
$exe = Join-Path $PSScriptRoot 'RGBMerge.exe'
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
    throw 'Place this script in the portable folder next to RGBMerge.exe.'
}
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($shortcutPath)
$link.TargetPath = $exe
$link.Arguments = '--tray'
$link.WorkingDirectory = $PSScriptRoot
$link.Save()
