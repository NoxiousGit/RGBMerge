# NoxxRGB

[![Ko-fi](https://img.shields.io/badge/Ko--fi-Noxious-434B56?logo=kofi&logoColor=FF5E5B)](https://ko-fi.com/noxiousdev)

NoxxRGB synchronizes RGB and ARGB lighting across a keyboard, mouse, motherboard, RAM, compatible ARGB controllers, fans, coolers and Arduino-driven LED strips. Eight lighting effects share one animation clock across the OpenRGB and Arduino outputs. It runs locally on Windows without an account, cloud services or telemetry.

- **One animation across devices.** The reference Uno drove 150 WS2812B LEDs at up to 60 FPS over 1 Mbaud with ACK/CRC. OpenRGB ran near 30 FPS. Each output reconnects independently. PC peripherals and ARGB zones must be supported by OpenRGB and expose Direct mode; Arduino strips are driven directly by NoxxRGB.
- **Customizable standalone Arduino fallback.** Choose which built-in autonomous effect runs when the Uno powers up or the PC stops sending frames. Christmas is the v1.0.0 default, but Fire, Nature, Server Rack, Cyberpunk and Matrix are also available. You can change the permanent default in the firmware, or implement your own effect in the open-source sketch. The next complete host frame returns control to Windows. See [how to customize the fallback](docs/NOEL-UNO.md#choosing-your-own-standalone-fallback).
- **Lightweight desktop app.** A 12-second Christmas benchmark with simulated outputs used 1.95% of one logical CPU and 34.06 MiB of resident memory. Hardware and driver overhead varies.
- **Windows tray and portable build.** Hide the window, keep the lighting running and optionally start at login. Version 1.0.0 ships as source. You can build the portable folder locally.

[Documentation française](docs/FR.md) · [Arduino standalone effects and fallback](docs/NOEL-UNO.md) · [Windows and firmware builds](docs/BUILD.md) · [Third-party notices](third_party/NOTICE.md)

| Effect | Description |
| --- | --- |
| Fire / Feu | Layered warm waves and embers |
| Nature | Layered green and organic waves |
| Server Rack | Activity indicators and occasional alerts |
| Cyberpunk | Synthwave pulses and moving sparks |
| Matrix | Green trails and bright drops |
| Arctic | Ice-blue layered waves |
| CPU Thermal / Thermique CPU | Arctic below the cold threshold and Fire above the hot threshold |
| Christmas / Noël | Deep red, fir green, gold and warm-white highlights |

## Quick start

1. For PC devices, install [OpenRGB](https://openrgb.org/) separately. Check that it detects the devices and enable its SDK server on loopback port 6742. Keep the SDK off untrusted networks. Configure zone sizes in OpenRGB.
2. For an Arduino strip, keep the sketch and both Christmas headers together and prepare the firmware as described in [BUILD.md](docs/BUILD.md). Either output can run independently.
3. For the source version, install Windows x64 CPython with Tcl/Tk, then run these commands in PowerShell.

       py -3.13 -m venv .venv
       .\.venv\Scripts\python.exe -m pip install -r requirements.txt
       .\.venv\Scripts\python.exe NoxxRGB_Sync.py

For the portable build on Windows 10 or 11 x64, install the [Microsoft Visual C++ v14 x64 runtime](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) if needed. Then extract the entire ZIP into a writable folder and double-click NoxxRGB.exe. The bundle includes its Python runtime. Close the window to hide it, and use **Ouvrir NoxxRGB** or **Quitter NoxxRGB** from the notification area. Pass --tray for a hidden launch. In an extracted Windows build, set_startup.ps1 creates an optional current-user startup shortcut. Run it with -Disable to remove it.

## Configuration

Settings, last mode and rotating logs live in %LOCALAPPDATA%\NoxxRGB. NOXXRGB_DATA_DIR optionally selects a different folder. Start once to generate defaults or copy [the example](NoxxRGB_config.example.json) as NoxxRGB_config.json into that folder. Restart after editing. The source and portable bundle use the same settings layout. Close any existing NoxxRGB instance before switching builds. For side-by-side tests, use a separate NOXXRGB_DATA_DIR and point each output at a separate device or a test endpoint. There is no account, cloud service, telemetry or automatic driver installation.

- **extra_device_contains** accepts case-insensitive name fragments. ["*"] selects controllers advertising Direct. An empty list disables general device selection.
- For grouped ASUS/PF360 output, set **pf360_device_contains** and **pf360_zone_contains** to the OpenRGB names. **pf360_leds** is a matching preference. OpenRGB determines the real zone size. The board and cooler are updated in one controller packet.
- The Arduino port is auto-selected when exactly one USB VID/PID matches. Set **arduino_port** for clones or supply **arduino_serial_number** locally when multiple boards match. Match **arduino_leds** to the sketch. The sample enables 1 Mbaud negotiation. Legacy firmware uses 115200. Enable **adalight_exact_count** only for a receiver requiring the exact-count header variant.
- Enable **openrgb_hotplug_rescan** for the optional BlackWidow profile (VID 1532/PID 0209). Configure **razer_blue_failed_keys** only for a keyboard with known failed LEDs.
- CPU Thermal uses an optional sensor helper. After filtering, the mode switches to Fire at 45 °C and returns to Arctic at 43 °C. Without a valid sample it falls back to Arctic. See [BUILD.md](docs/BUILD.md).

## Compatibility and limitations

| Hardware or scenario | Evidence |
| --- | --- |
| ASUS TUF GAMING B550-PLUS WIFI II and Cooler Master PF360 | Baseline physical color validation, including Christmas. On the candidate, the grouped controller received live SDK output throughout all eight modes. |
| Corsair Vengeance RGB Pro DDR4 (two DIMMs), Corsair M65 PRO and Razer BlackWidow (132 LEDs) | Baseline physical color checks. The candidate sent live SDK output during all eight modes and recovered these controllers after a rescan. |
| Arduino Uno ATmega328P and 150 WS2812B on D6 | Baseline and candidate verified on hardware at 1 Mbaud with ACK/CRC. The candidate sent four solid-color patterns and all eight modes. |
| Ryzen 7 5700 | Baseline temperature reading with a compatible local driver and permissions. Candidate rendered the fallback on hardware during a session without a valid sensor reading. The threshold policy is also tested with simulated readings. |
| Physical Windows sleep and wake | Automated event, timing and reconnect simulations. Physical sleep, wake and reboot are pending for v1.0.0. |
| Other hardware, adapters and LED counts | Synthetic devices and counts exercised. Physical compatibility unverified. |

The SDK v5 rescan affects all clients on the OpenRGB server. An older SDK can be polled for devices it already lists. Blackout on sleep is best effort. An externally powered Uno can return to its standalone effect while Windows sleeps. Shutdown and display-only sleep may follow different hardware policies. OpenRGB, sensor drivers and firmware binaries are separate from the Windows ZIP.

## Troubleshooting

- **No PC devices** — Confirm OpenRGB lists them, the SDK endpoint matches the settings and the devices advertise Direct. Stop competing RGB tools. Click **Reconnecter** after enumeration settles.
- **Strip is missing** — Check the COM port, close Serial Monitor and stop other apps using the port. Set the port or USB VID/PID for clones.
- **Uno appears as an unknown USB device** - An ATmega16U2 in DFU mode can appear as USB ID 03EB:2FEF and have no COM port. Check Device Manager for the normal Arduino USB serial device (2341:0043 on the reference Uno). Once Windows shows the COM port again, use OpenRGB's device rescan and let NoxxRGB reconnect automatically. In the observed recovery, the port returned around the rescan and NoxxRGB resumed with ACK/CRC. The rescan's role in restoring USB enumeration remains unknown. If DFU persists, disconnect USB and any separate power to the Uno, then reconnect USB directly and check Device Manager again. Flashing is unnecessary for this check.
- **Wrong strip colors or count** — Check LED type, color order, pin and length in the sketch. A legacy receiver may require the alternate Adalight header.
- **An ASUS zone is dark after wake** — Check zone sizing, permit time for detection and click **Reconnecter**. Check the standalone Aura settings if the controller changes modes again.
- **CPU temperature unavailable** — Check the helper, supported sensors and permissions. Lighting continues in Arctic in CPU Thermal mode.
- **Reporting a problem** — Share a short log excerpt with personal paths, device serials and private addresses removed.

## License

Copyright © 2026 NoxiousGit. NoxxRGB is licensed under the [GNU General Public License version 3 only](LICENSE) (SPDX identifier GPL-3.0-only). Third-party components retain their [own terms](third_party/NOTICE.md).

## Support the project

[Ko-fi donations](https://ko-fi.com/noxiousdev) help fund development and maintenance. Donations are optional. Access to the project is the same for everyone, and donations do not include proprietary content.
