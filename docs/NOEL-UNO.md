# Arduino Uno autonomous Christmas

Christmas uses the same red and fir-green palette and the same gold and warm-white bulbs as Windows. Fixed-point time and interpolation drive the fades with flash-resident tables. The target is an ATmega328P Uno at 16 MHz with 150 WS2812B LEDs on D6. FastLED retains TypicalLEDStrip correction and the nominal 800 mA cap at 5 V.

The Uno runs Christmas at startup and after about two seconds without complete host frames. The host takes over as soon as its frame completes. The NoXX handshake, negotiated 1 Mbaud, ACK and CRC remain in use. WS2812B transmission masks interrupts for about 4.5 ms, so an unsynchronized initial header can overlap a local LED refresh. The Arduino keeps the serial port at the negotiated baud across frame loss until reset or renegotiation.

- AVR Boards 1.8.3 and FastLED 3.5.0. Application flash 12,454 of 32,256 bytes. Static SRAM 1,261 of 2,048 bytes. The 787-byte remainder is available to stack and dynamic allocations. Physical peak stack usage is unknown. The shipping firmware exposes no stack telemetry.
- The fixed-point renderer matched its native C++ witness across 1,800 frames. Against the original Windows rendering, mean absolute channel deviation was 0.0385 out of 255, with a maximum of 5.
- The device acknowledged 1,253 frames, with zero CRC errors, at sustained rates of 58.9–60.0 frames/s. Three pauses of about four seconds reused the exact same serial connection. The first frame on return was validated in 17.6–18.5 ms. These timings measure the host-side write and acknowledgement.

Use M0 through M4 for temporary manual effects and M7 to switch back to Christmas. These commands do not alter EEPROM. Keep both headers with the sketch when building.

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
