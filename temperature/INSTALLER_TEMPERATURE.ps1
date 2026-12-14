$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$library = Join-Path $taskRoot 'temperature\lib\LibreHardwareMonitorLib.dll'
if (-not (Test-Path -LiteralPath $library)) { throw 'LibreHardwareMonitorLib.dll absent du dossier temperature/lib.' }
& $compiler /nologo /target:exe /platform:x64 ("/out:" + (Join-Path $taskRoot 'temperature\NoxxTemperature.exe')) ("/reference:" + $library) (Join-Path $taskRoot 'temperature\NoxxTemperature.cs')
if ($LASTEXITCODE -ne 0) { throw 'Compilation du capteur impossible.' }
Write-Output 'Capteur CPU local compilé.'
