$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
$root=(Get-Location).Path
$work=Join-Path $root 'build/native'
New-Item -ItemType Directory -Path $work -Force | Out-Null
Push-Location $work
try {
  curl.exe --retry 3 -fsSL https://zlib.net/zlib-1.4.tar.gz -o zlib.tar.gz
  if ((Get-FileHash zlib.tar.gz).Hash -ne '02dd159783677a749c04adbdd02b55b8a2bcc7e054f51b76b549199a916ad584') {throw 'zlib checksum'}
  tar -xf zlib.tar.gz
  cmake -S zlib-1.4 -B zbuild -A x64 -DZLIB_BUILD_STATIC=OFF
  cmake --build zbuild --config Release --parallel 4
  ctest --test-dir zbuild -C Release --output-on-failure
  $dll=@(Get-ChildItem zbuild/Release/*.dll)
  if($dll.Count -ne 1){throw 'Expected one zlib DLL'}
  Copy-Item $dll[0].FullName zlib1.dll
  git init -q cpython
  git -C cpython fetch -q --depth 1 https://github.com/python/cpython.git cbc944f4bc59639a444dd971c737788ba2283a91
  git -C cpython checkout -q --detach cbc944f4bc59639a444dd971c737788ba2283a91
  $msbuild = & (Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio\Installer\vswhere.exe') -latest -products * -requires Microsoft.Component.MSBuild -find 'MSBuild\**\Bin\MSBuild.exe' | Select-Object -First 1
  $toolset=if($msbuild -match '2022'){'v143'}else{'v145'}
  & $msbuild cpython/PCbuild/_freeze_module.vcxproj /m:4 "/p:PlatformToolset=$toolset" /v:minimal /p:Platform=x64 /p:Configuration=Release /p:IncludeExternals=true "/p:zlibDir=$work\zlib-1.4"
  & $msbuild cpython/PCbuild/pythoncore.vcxproj /m:4 "/p:PlatformToolset=$toolset" /v:minimal /p:Platform=x64 /p:Configuration=Release /p:IncludeExternals=true "/p:zlibDir=$work\zlib-1.4"
  Copy-Item cpython/PCbuild/amd64/python313.dll .
} finally {Pop-Location}