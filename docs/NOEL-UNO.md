# Arduino Uno standalone effects and Christmas fallback

Christmas uses the same red and fir-green palette and the same gold and warm-white bulbs as Windows. Fixed-point time and interpolation drive the fades with flash-resident tables. The target is an ATmega328P Uno at 16 MHz with 150 WS2812B LEDs on D6. FastLED retains TypicalLEDStrip correction and the nominal 800 mA cap at 5 V.

With the unmodified v1.0.0 firmware, the Uno runs Christmas at startup and after about two seconds without complete host frames. The host takes over as soon as its frame completes. The NoXX handshake, negotiated 1 Mbaud, ACK and CRC remain in use. WS2812B transmission masks interrupts for about 4.5 ms, so an unsynchronized initial header can overlap a local LED refresh. The Arduino keeps the serial port at the negotiated baud across frame loss until reset or renegotiation.

- AVR Boards 1.8.3 and FastLED 3.5.0. Application flash 12,454 of 32,256 bytes. Static SRAM 1,261 of 2,048 bytes. The 787-byte remainder is available to stack and dynamic allocations. Physical peak stack usage is unknown. The shipping firmware exposes no stack telemetry.
- The fixed-point renderer matched its native C++ witness across 1,800 frames. Against the original Windows rendering, mean absolute channel deviation was 0.0385 out of 255, with a maximum of 5.
- The device acknowledged 1,253 frames, with zero CRC errors, at sustained rates of 58.9–60.0 frames/s. Three pauses of about four seconds reused the exact same serial connection. The first frame on return was validated in 17.6–18.5 ms. These timings measure the host-side write and acknowledgement.

Use M0 through M4 for temporary manual effects and M7 to switch back to Christmas. These commands do not alter EEPROM. Keep both headers with the sketch when building.

## Choosing your own standalone fallback

Christmas is the reference default, not a required effect. The Arduino can animate the strip independently whenever it has power and the host is not sending frames. The six built-in autonomous effects are:

| Mode ID | Serial command | Effect |
| --- | --- | --- |
| 0 | `M0` | Fire |
| 1 | `M1` | Nature |
| 2 | `M2` | Server Rack |
| 3 | `M3` | Cyberpunk |
| 4 | `M4` | Matrix |
| 7 | `M7` | Christmas |

Arctic and CPU Thermal are Windows-rendered effects, not built-in autonomous firmware modes. The serial commands are temporary: a complete host frame resets the selected fallback to the compiled default, and a board reset also restores that default. There is no EEPROM persistence or Windows UI setting for the autonomous default in v1.0.0. Close the host application before sending manual commands and use the board's current serial baud rate (115200 after reset, or the negotiated rate if it has not been reset).

### Set a permanent default

In [`NoxxRGB_OpenRGB_Hybrid_v2.ino`](../NoxxRGB_OpenRGB_Hybrid_v2.ino), keep `CHRISTMAS_FALLBACK_MODE` equal to `7`: it identifies the Christmas renderer, not just the default. Add a separate constant next to it, for example:

```cpp
#define CHRISTMAS_FALLBACK_MODE 7
#define DEFAULT_FALLBACK_MODE  0  // Fire; choose 0, 1, 2, 3, 4 or 7
```

Replace the two uses of `CHRISTMAS_FALLBACK_MODE` that assign the default (the global initializer and the assignment after a complete host frame):

```cpp
uint8_t fallbackMode = DEFAULT_FALLBACK_MODE;
// In READ_DATA, after a complete host frame:
fallbackMode = DEFAULT_FALLBACK_MODE;
```

Leave the renderer condition `if (fallbackMode == CHRISTMAS_FALLBACK_MODE)` unchanged. Recompile and upload your customized sketch following [the build guide](BUILD.md#arduino-uno), keeping a known-good firmware image for recovery. Check startup, host takeover and the return to the chosen effect after about two seconds without frames. The customized firmware has a different HEX from the reference build; the reference hashes and measurements below do not certify a modified build.

### Add a custom animation

The open-source sketch also allows you to implement your own standalone effect in the local rendering path. Give it a distinct mode ID, update the local mode dispatch (and serial command handling if desired), and select it as the compiled default. Preserve the host-frame priority, non-blocking serial handling, memory and timing limits, and FastLED power cap. Compile and validate the customized firmware on your own board; arbitrary custom effects are not selectable out of the box.

## Reference image and memory observations

Application HEX SHA-256 from two Arduino IDE builds with AVR GCC 7.3.0 and the versions above is 7b4d0a0143757c0d22414f7b35dd1c670c377044e095351ea03c327bfc85a2eb. Use the three source files together. Keep your original application image separately for recovery.

AVR8js 0.21.1 tracked the stack pointer after each instruction and interrupt dispatch on that HEX at 16 MHz. Subtracting the observed depth from 787 gives the remaining space before any dynamic allocation. These observations cover the paths exercised and do not bound every possible interrupt ordering.

| Scenario | Peak stack bytes | Remaining bytes |
| --- | ---: | ---: |
| Startup, standalone Christmas, timeout and return | 130 | 657 |
| Negotiated 1 Mbaud, 120 frames at 60 fps | 130 | 657 |
| 250 closely spaced frames and separate black/white bursts | 132 | 655 |
| Temporary M0 and M1, worst observed | 204 | 583 |

The serial stress run injected one byte every 15 microseconds with the UART configured at 1 Mbaud. A separate synthetic stream at 10 to 13 microseconds per byte missed the first ACK in the emulator. At 14 microseconds, 30 frames passed. Use NoxxRGB's negotiated, ACK-paced protocol. The physical USB results above apply to the tested Uno and USB bridge. The fallback timeout starts at the last complete frame. A partial packet expires after 500 ms. At startup the board listens at 115200 baud. The standalone animation targets 30 fps.
