# Windows x64 payload dependencies

The internal release inventory maps every payload file to its component, version or provenance status, applicable notices and SHA-256. It also records PE machine, subsystem, timestamp and certificate-table size. The embedded inventory lists the PyInstaller CArchive, PYZ and standard-library ZIP separately. A certificate-table entry alone does not establish signature trust.

| Runtime component | Version | License or status |
| --- | --- | --- |
| CPython, standard library and extensions | 3.13.16 | PSF-2.0 and PSF installer notices |
| Tcl/Tk | 8.6.15 | Tcl/Tk permissive notices. Bundled Tcl packages identify themselves in the tree. |
| OpenSSL | Excluded | The portable omits the SSL and OpenSSL hash extensions. SHA-256 uses CPython’s built-in implementation. |
| Expat used by pyexpat | 2.8.5 | MIT |
| zlib | 1.4 | zlib license. Rebuilt for Tcl and the CPython core. PyInstaller 6.22.3 uses its own reduced 1.3.2 bootloader sources. |
| libffi | 3.4.4 from the [CPython 3.13.16 build specification](https://github.com/python/cpython/blob/v3.13.16/PCbuild/python.props), ABI 8 | MIT |
| Microsoft UCRT and API-set DLLs | Windows 10/11 | Supplied by Windows |
| Microsoft Visual C++ runtime | v14 x64 | External Microsoft prerequisite |
| openrgb-python | 0.3.6 | GPLv3 upstream notice. Corresponding sources required. |
| pystray | 0.19.5 | LGPLv3 upstream notice. Corresponding sources and a tested recombination path required. |
| pyserial | 3.5 | BSD-3-Clause |
| six | 1.17.0 | MIT |
| Pillow | 13.0.0 | MIT-CMU plus third-party notices retained from the wheel |
| PyInstaller bootloader and runtime | 6.22.3 | GPL with the bootloader distribution exception. Consult upstream notice. |

Pillow's matching build wheel reports FreeType 2.14.3, Little CMS 2.19, libwebp 1.6.0, libavif 1.4.2, libjpeg-turbo 3.2.0, OpenJPEG 2.5.4, zlib-ng 2.3.3, libtiff 4.7.2, libraqm 0.11.0, FriBidi 1.0.16 and HarfBuzz 14.5.0. Use the Pillow notice for the full license text and validate native components not surfaced by feature reporting before public distribution.

The build input manifest pins PyInstaller hooks 2026.7, setuptools 84.2.1, packaging 26.0, altgraph 0.17.5, pefile 2024.8.26 and pywin32-ctypes 0.2.3 alongside the runtime requirements. The wheel hash file records the exact local inputs. OpenRGB, LibreHardwareMonitor, Arduino tooling and drivers are external dependencies and are provided separately by their respective projects.
