#pragma once
#include "ChristmasTables.h"

static uint8_t christmasBlend(uint8_t base, uint8_t target, uint16_t strength) {
  const int16_t difference = (int16_t)target - base;
  return (uint8_t)(((int32_t)base * 32768L + (int32_t)difference * strength) >> 15);
}

static void renderChristmas(CRGB* pixels, uint16_t basePhase, uint32_t sparklePhase) {
  for (uint8_t i = 0; i < 150; i++) {
    const uint16_t position = pgm_read_word(&christmasPositions[i]);
    const uint8_t slot = (uint16_t)(position + basePhase) >> 8;
    pixels[i] = CRGB(pgm_read_byte(&christmasColors[slot][0]),
                     pgm_read_byte(&christmasColors[slot][1]), 0);
  }

  for (uint8_t i = 0; i < sizeof(christmasBulbs) / sizeof(christmasBulbs[0]); i++) {
    const ChristmasBulb& bulb = christmasBulbs[i];
    const uint32_t phase = sparklePhase + pgm_read_dword(&bulb.phase);
    const uint8_t sample = phase >> 24;
    const uint8_t fraction = phase >> 16;
    const uint16_t left = pgm_read_word(&christmasEnvelope[sample]);
    const uint16_t right = pgm_read_word(&christmasEnvelope[(uint8_t)(sample + 1)]);
    const uint16_t envelope = ((uint32_t)left * (256 - fraction) +
                               (uint32_t)right * fraction + 128) >> 8;
    if (envelope < 492) continue;  // 1.5% of Q15

    const uint8_t center = pgm_read_byte(&bulb.center);
    const uint8_t r = pgm_read_byte(&bulb.r);
    const uint8_t g = pgm_read_byte(&bulb.g);
    const uint8_t b = pgm_read_byte(&bulb.b);
    // Fixed bulb positions always leave one neighboring LED on each side.
    for (uint8_t led = center - 1; led <= center + 1; led++) {
      const uint16_t strength = ((uint32_t)envelope * (led == center ? 174 : 49) + 128) >> 8;
      CRGB& pixel = pixels[led];
      pixel.r = christmasBlend(pixel.r, r, strength);
      pixel.g = christmasBlend(pixel.g, g, strength);
      pixel.b = christmasBlend(pixel.b, b, strength);
    }
  }
}
