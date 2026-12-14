# Building RGBMerge

## Windows x64

Use PowerShell 7.4+, Visual Studio C++ x64 tools with the Windows SDK, Git and CMake. The native step builds zlib 1.4 from the SHA-256 pinned upstream tarball, then builds the freeze tool and python313.dll from the CPython 3.13.16 commit using these same sources. The packaging step replaces both runtime DLLs only in the output directory and checks imports, Tcl/Tk and both compression engines. The source interpreter is never overwritten. Use a fresh build directory for each build.

Use official CPython 3.13.16 x64 with Tcl/Tk, a fresh checkout and a clean virtual environment. Record the upstream installer checksum and retain the exact wheelhouse.

    py -3.13 -m venv .venv
    $python = (Resolve-Path .\.venv\Scripts\python.exe).Path
    & $python -m pip download --only-binary=:all: -r requirements-build.txt -d wheelhouse
    Get-Content tools/wheels.sha256 | ForEach-Object {
        $expected, $file = $_ -split '  ', 2
        if ((Get-FileHash -LiteralPath (Join-Path wheelhouse $file)).Hash -ne $expected) { throw $file }
    }
    & $python -m pip install --only-binary=:all: --no-index --find-links wheelhouse -r requirements-build.txt
    & $python -m pip check
    & $python -m unittest discover -s tests -v
    .\tools\build_native.ps1
    .\tools\build_windows.ps1 -Python $python

Run a current pip-audit separately on both manifests and review advisories for the interpreter and frozen native libraries. Save resolved versions, wheel hashes and audit output with the release build.

Use an extracted **one-directory ZIP**. Preserve the file tree, include the approved project license and provide the complete notices and corresponding sources required by GPL and LGPL. See the [redistribution checklist](../third_party/NOTICE.md). Package from dist/RGBMerge with a reviewed file list. No installer is needed for the app or its optional login shortcut.

Build twice in independent directories with the same verified wheels. Compare file lists and SHA-256 of every payload file. Inspect PE version resources, publisher signature, DLL and PYZ contents, embedded debug paths and package notices. Record the final ZIP hash. Keep the app unsigned until a signing identity is approved. Validate the extracted bundle on a clean Windows x64 VM without Python, including tray open/quit, a path with spaces, non-admin usage, unavailable hardware and optional shortcut removal.

## Arduino Uno

Use a trusted Arduino CLI installation. Pin the core and FastLED to the reference inputs.

    arduino-cli core update-index
    arduino-cli core install arduino:avr@1.8.3
    arduino-cli lib install FastLED@3.5.0
    .\tools\build_firmware.ps1

Record the Arduino CLI and compiler versions. Compare the HEX from two independent builds with the same CLI, core and library. To upload from the IDE, place a copy of the sketch and both Christmas headers in a folder named after the sketch, select Arduino Uno and the correct port, then compile and upload. Keep your working firmware before uploading. RGBMerge does not flash the board.

The reference sketch uses 150 WS2812B LEDs, GRB wire order and data pin D6. Match the host count to the sketch. Use a supply suitable for the strip and share ground with the Arduino. The sketch requests a nominal 800 mA FastLED cap. USB selection defaults to Uno VID/PID 2341:0043. Select a COM port or VID/PID for compatible adapters. The unmodified v1.0.0 Uno starts in autonomous Christmas and returns to it about two seconds after the last complete frame. M0 through M4 select a temporary local effect, and M7 selects Christmas. To choose a different permanent fallback (Fire, Nature, Server Rack, Cyberpunk, Matrix or Christmas), or implement a new autonomous animation, see [choosing your own standalone fallback](NOEL-UNO.md#choosing-your-own-standalone-fallback). These commands leave EEPROM intact. The board starts at 115200 and can negotiate 1 Mbaud with ACK/CRC on displayed frames. Arctic and CPU Thermal remain Windows-rendered.

## Optional CPU helper

Obtain the upstream LibreHardwareMonitor 0.9.6 .NET Framework release from the official GitHub project. Place its matching library and runtime dependencies under temperature/lib. Run temperature/INSTALLER_TEMPERATURE.ps1 to build the helper. For a frozen app, put the helper and its private dependencies in a trusted directory and set temperature_helper_dir to that directory. Some CPU sensors require a separate driver and elevated access. Driver installation is independent of RGBMerge.

### Isolated Arduino CLI build on Linux or WSL

Install Arduino CLI 1.6.0 from the official release and run `bash tools/build_firmware.sh`. It uses fresh CLI data, download and sketchbook directories. The script compiles without opening a serial port. The same sketch was compiled with Arduino IDE 1.8.20 in an interactive Windows session, AVR Boards 1.8.3 and FastLED 3.5.0. The Christmas build uses 12,454 bytes of program flash and 1,261 bytes of static SRAM. This leaves 787 bytes for stack and dynamic allocations.

## Windows runtime and LGPL recombination

The portable uses the system UCRT and the [Microsoft Visual C++ v14 x64 runtime](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist). The packaging step omits local copies and unused OpenSSL extensions. RGBMerge uses plain loopback TCP for the SDK and built-in SHA-256 for its instance lock. Retain these exclusions when reproducing the portable.

To replace pystray, unpack the matching upstream archive from the corresponding sources ZIP. In the build environment above, install the modified pystray package using pip install --no-deps --force-reinstall followed by the path to its source directory or rebuilt wheel. Check the import location and rerun tools/build_windows.ps1 using that interpreter. Keep a compatible API and test opening and quitting from the notification area. The build script uses the environment as installed. Preserve recipients’ rights to modify and debug the library. The companion ZIP also contains the openrgb-python source. Both archives can be retrieved using tools/fetch_corresponding_sources.py.
