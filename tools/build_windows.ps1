param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONHASHSEED = '0'
$env:SOURCE_DATE_EPOCH = '1767225600'
# Both checks apply to the release interpreter, including Windows DLLs and ABI.
& $Python -c "import sys,struct; assert (sys.platform,sys.version_info[:3],struct.calcsize('P')) == ('win32',(3,13,16),8)"
if ($LASTEXITCODE -ne 0) { throw 'Use CPython 3.13.16 for Windows x64 in a dedicated virtual environment.' }
Push-Location -LiteralPath $root
try {
    & $Python -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'Dependency check failed.' }
    & $Python -m unittest discover -s tests -q
    if ($LASTEXITCODE -ne 0) { throw 'Tests failed.' }
    & $Python -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --version-file tools/windows_version.txt --name RGBMerge --hidden-import pystray._win32 RGBMerge.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
    $app = Join-Path $root 'dist\RGBMerge'
    # Only strip private copies from the freshly generated PyInstaller output.
    $runtime = Join-Path $app '_internal'
    $excluded = @('_ssl.pyd', '_hashlib.pyd', 'libssl-3.dll', 'libcrypto-3.dll', 'ucrtbase.dll')
    Get-ChildItem -LiteralPath $runtime -File | Where-Object {
        $_.Name -in $excluded -or $_.Name -like 'api-ms-win-*.dll' -or $_.Name -like 'vcruntime*.dll'
    } | Remove-Item -ErrorAction Stop
    Copy-Item -LiteralPath @('README.md','CHANGELOG.md','RGBMerge_config.example.json','third_party','docs','tools\set_startup.ps1') -Destination $app -Recurse
    & $Python tools\collect_notices.py (Join-Path $app 'third_party')
    if ($LASTEXITCODE -ne 0) { throw 'License collection failed.' }
    Copy-Item -LiteralPath 'tools\wheels.sha256' -Destination (Join-Path $app 'BUILD-WHEELS.sha256')
    if (Test-Path -LiteralPath LICENSE) { Copy-Item -LiteralPath LICENSE -Destination $app }
    & $Python tools/verify_native.py $app
    if ($LASTEXITCODE -ne 0) { throw 'Native runtime check failed.' }
    Write-Output "Built $app. Complete the redistribution checklist in docs/BUILD.md before archiving."
} finally {
    Pop-Location
}
