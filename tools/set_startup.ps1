param([switch]$Disable)
$ErrorActionPreference = 'Stop'
$shortcutPath = Join-Path ([Environment]::GetFolderPath('Startup')) 'NoxxRGB Portable.lnk'
if ($Disable) {
    if (Test-Path -LiteralPath $shortcutPath) { Remove-Item -LiteralPath $shortcutPath }
    return
}
$exe = Join-Path $PSScriptRoot 'NoxxRGB.exe'
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
    throw 'Place this script in the portable folder next to NoxxRGB.exe.'
}
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($shortcutPath)
$link.TargetPath = $exe
$link.Arguments = '--tray'
$link.WorkingDirectory = $PSScriptRoot
$link.Save()
