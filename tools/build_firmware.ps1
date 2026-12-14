param(
    [string]$ArduinoCli = 'arduino-cli',
    [string]$Output = (Join-Path $PSScriptRoot '..\build\firmware')
)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$work = Join-Path ([IO.Path]::GetTempPath()) ('noxx-firmware-' + [guid]::NewGuid())
$name = 'RGBMerge_OpenRGB_Hybrid_v2'
$sketch = Join-Path $work $name
New-Item -ItemType Directory -Path $sketch -Force | Out-Null
New-Item -ItemType Directory -Path $Output -Force | Out-Null
$outputPath = (Resolve-Path -LiteralPath $Output).Path
Copy-Item -LiteralPath @((Join-Path $project "$name.ino"), (Join-Path $project "ChristmasRender.h"), (Join-Path $project "ChristmasTables.h")) -Destination $sketch
& $ArduinoCli compile --fqbn arduino:avr:uno --output-dir $outputPath --build-path (Join-Path $work 'build') $sketch
if ($LASTEXITCODE -ne 0) { throw 'Arduino compilation failed.' }
Get-FileHash -LiteralPath (Join-Path $outputPath "$name.ino.hex") -Algorithm SHA256
