# Arduino Uno standalone effects and fallback

Christmas uses the same red and fir-green palette and the same gold and warm-white bulbs as Windows. Fixed-point time and interpolation drive the fades with flash-resident tables. The target is an ATmega328P Uno at 16 MHz with 150 WS2812B LEDs on D6. FastLED retains TypicalLEDStrip correction and the nominal 800 mA cap at 5 V.

With the unmodified v1.0.0 firmware, the Uno runs Christmas at startup and after about two seconds without complete host frames. The host takes over as soon as its frame completes. The NoXX handshake, negotiated 1 Mbaud, ACK and CRC remain in use. WS2812B transmission masks interrupts for about 4.5 ms, so an unsynchronized initial header can overlap a local LED refresh. The Arduino keeps the serial port at the negotiated baud across frame loss until reset or renegotiation.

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

In [`RGBMerge_OpenRGB_Hybrid_v2.ino`](../RGBMerge_OpenRGB_Hybrid_v2.ino), keep `CHRISTMAS_FALLBACK_MODE` equal to `7`: it identifies the Christmas renderer, not just the default. Add a separate constant next to it, for example:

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
