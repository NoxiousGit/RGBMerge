# Third-party licensing and redistribution

| Component | License and role |
| --- | --- |
| [OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB) | GPL-2.0 project. User-installed SDK server, a separate process contacted over TCP. |
| [openrgb-python 0.3.6](https://github.com/jath03/openrgb-python) | The installed release includes the GPL version 3 text. RGBMerge imports its controller and packing classes. Treat the Windows bundle as a GPLv3 combined work. |
| [pyserial 3.5](https://github.com/pyserial/pyserial) | BSD-3-Clause. Preserve copyright, conditions and disclaimer. |
| [pystray 0.19.5](https://github.com/moses-palmer/pystray) | LGPL-3.0. For a frozen bundle, provide the corresponding source and a workable relinking/recombination path under the applicable terms. |
| [Pillow 13.0.0](https://pypi.org/project/pillow/13.0.0/) | MIT-CMU. Account for bundled wheel components and their notices and terms. The tray icon is drawn in code. |
| [six 1.17.0](https://pypi.org/project/six/1.17.0/) | MIT. Transitive dependency of pystray. |
| [CPython](https://www.python.org/downloads/release/python-31316/) and Tcl/Tk | PSF license and bundled component notices, including Tcl/Tk and other native runtime components. Windows supplies UCRT. Install the Microsoft VC++ v14 x64 runtime separately if needed. |
| [zlib 1.4](https://zlib.net/) | zlib license. Rebuilt as zlib1.dll for Tcl and linked into the rebuilt CPython 3.13.16 core. The core uses unmodified CPython sources with a newer compression library. This is a project build. |
| [PyInstaller](https://pyinstaller.org/en/stable/license.html) | GPL-2.0-or-later with the bootloader exception. Its build tools also include hooks-contrib, setuptools, packaging, altgraph, pefile and pywin32-ctypes. Determine which artifacts the bundle actually contains. |
| [FastLED 3.5.0](https://github.com/FastLED/FastLED/tree/3.5.0) | MIT. Layered wave code draws on the Pacifica example by Mark Kriegsman and Mary Corey March. See [FastLED-MIT.txt](FastLED-MIT.txt). |
| [Arduino AVR core](https://github.com/arduino/ArduinoCore-avr) / avr-libc | Arduino core components under LGPL, avr-libc with file-specific terms. Inspect linked objects and provide applicable source and relinking materials before distributing HEX. |
| [Adafruit Adalight](https://github.com/adafruit/Adalight) | RGBMerge uses its wire framing convention with optional ACK/CRC extension. |
| [LibreHardwareMonitor 0.9.6](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/tree/v0.9.6) | MPL-2.0 with third-party notices. Optional user-provided runtime. PawnIO and vendor drivers are separate. |

For binary distribution, the companion source archive provides openrgb-python and pystray for the Windows package. Keep these sources available alongside the project source and the binary. Follow the [recombination procedure](../docs/BUILD.md) to rebuild with a modified pystray. Inspect firmware obligations separately before offering a HEX. The source candidate includes the sketch and optional C# helper source. Historical executables, vendor DLLs, driver packages, firmware dumps and diagnostic tools are excluded.

The dependency license texts for openrgb-python, pystray, pyserial and six are included here.
The GPLv3 text beside the LGPLv3 text also applies to the terms incorporated by LGPLv3.
RGBMerge is licensed under [GPL-3.0-only](../LICENSE).

Product names identify compatibility or interoperability. Trademarks remain with their respective holders.
