# Changelog

## v1.0.2 — RGBMerge

- Rebuild the Tcl compression library and CPython core with zlib 1.4.
- Fix the README text encoding and test French labels in CI.
- Preserve the eight effects, existing profiles and Uno protocol.

## v1.0.1 — RGBMerge

- Rename the Windows app and import existing NoxxRGB settings and last mode without overwriting the originals.
- Synchronize the reconnection test with the actual frame sent on the second connection.
- Keep the Uno protocol unchanged. No firmware update is required.

## v1.0.0 — NoxxRGB

- Eight synchronized effects, including Christmas.
- Arduino Uno autonomous Christmas at startup and after the host stream stops.
- Independent OpenRGB and Arduino output, with serial ACK/CRC where supported.
- Windows notification area, optional login shortcut, and per-user settings.
- Generic hardware selection and optional ASUS/PF360 mapping and BlackWidow recovery profile.
- Bounded logging, standard Adalight frame length, and fallback inventory on older OpenRGB SDK servers.
- Optional CPU temperature response and opportunistic LED blackout before sleep.
