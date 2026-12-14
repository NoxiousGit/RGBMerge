# NoxxRGB v1.0.0

NoxxRGB for Windows x64 synchronizes OpenRGB devices and an Arduino-driven LED strip. The first release includes eight effects, including Christmas, a notification-area interface, per-user preferences and an optional login shortcut.

## Installation

Download the source archive. The [build guide](BUILD.md) covers the portable Windows folder and optional Uno firmware. Follow the [English setup guide](../README.md) or [guide français](FR.md) for device discovery, LED counts, OpenRGB SDK setup and Arduino configuration. Stop the existing instance before migrating a configuration or driving the same hardware from the portable app.

## Validation and limits

The application candidate passed 63 automated tests. An existing comparison matched 4,320 frames across eight effects. Live tests covered 150 WS2812B LEDs on an Arduino Uno, an ASUS TUF B550-PLUS WiFi II with a Cooler Master PF360, two Corsair Vengeance RGB Pro DDR4 DIMMs, a Corsair M65 PRO, and a Razer BlackWidow. The CPU Thermal effect ran in its Arctic fallback during this hardware test. Physical Windows sleep/wake and reboot were not tested for v1.0.0.

The Uno source builds with Arduino AVR Boards 1.8.3 and FastLED 3.5.0. The release contains the Uno sketch and both Christmas headers as source. The Uno runs Christmas at startup and after loss of complete host frames. Three same-port resumptions confirmed the first frame at 1 Mbaud. The test windows sustained 58.9 to 60.0 frames/s with zero CRC errors.

This source release excludes precompiled binaries. Clean Windows startup and full tray menu validation remain open. OpenRGB and any sensor helper or driver are installed separately.

See [Uno timing and memory limits](NOEL-UNO.md). Released under [GPL-3.0-only](../LICENSE).
