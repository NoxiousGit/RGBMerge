// Layered wave routines draw on FastLED's Pacifica example by Mark Kriegsman and Mary Corey March.
// See third_party/FastLED-MIT.txt.
#define FASTLED_ALLOW_INTERRUPTS 0
#include <FastLED.h>
#include <avr/pgmspace.h>
#include <util/crc16.h>
#include "ChristmasRender.h"

// ============================================================
// NOXX RGB - HYBRID AUTONOME + OPENRGB / ADALIGHT
// ============================================================
// Noël au démarrage et après la perte du flux Adalight.
// M0..M4 choisissent un effet local pour la session, M7 revient à Noël.
// La réception d'une trame complète rétablit immédiatement le pilotage PC.
// ============================================================

// --- CONFIGURATION MATÉRIELLE ---
#define DATA_PIN                 6
#define NUM_LEDS                 150
#define MAX_POWER_MILLIAMPS      800
#define LED_TYPE                 WS2812B
#define COLOR_ORDER              GRB

// --- OPENRGB / ADALIGHT ---
#define SERIAL_BAUD              115200
#define OPENRGB_TIMEOUT_MS       2000UL
#define PARTIAL_FRAME_TIMEOUT_MS 500UL

// --- MODE AUTONOME PAR DÉFAUT ---
#define CHRISTMAS_FALLBACK_MODE  7
#define FALLBACK_FIRE_BRIGHTNESS 160  // ~63 % du feu autonome initial
#define FALLBACK_FIRE_SPEED_DIVISOR 2

// Timer1 at F_CPU/64 keeps time through WS2812 interrupt masking.
static_assert(F_CPU == 16000000UL && NUM_LEDS == 150, "Christmas tables require the reference Uno and strip");
static const uint16_t CHRISTMAS_INTERVAL_TICKS = 8333;  // 30 fps at 4 us/tick
static const uint8_t HANDSHAKE_GRACE_MS = 120;
static uint16_t christmasTimer;
static uint16_t lastChristmasDisplay;
static uint32_t christmasBasePhase;
static uint32_t christmasSparklePhase;
static bool christmasFirstFrame = true;

CRGB leds[NUM_LEDS];
uint8_t fallbackMode = CHRISTMAS_FALLBACK_MODE;

// Prototypes des effets
void organic_logic(uint32_t ms);
void server_rack_logic();
void cyberpunk_logic();
void matrix_logic();
void render_layer(CRGBPalette16 p, uint16_t cistart, uint16_t wavescale, uint8_t bri, uint16_t ioff);

// ============================================================
// ADALIGHT - PARSEUR NON BLOQUANT
// Protocole : "Ada" + countHi + countLo + checksum + RGB...
// count transmis = nombre de LED - 1
// checksum = countHi XOR countLo XOR 0x55
// ============================================================
enum SerialState : uint8_t {
  SEEK_MAGIC,
  READ_HI,
  READ_LO,
  READ_CHECKSUM,
  READ_DATA,
  READ_MODE_COMMAND,
  READ_BAUD_COMMAND
};

SerialState serialState = SEEK_MAGIC;

const uint8_t adalightMagic[3] = {'A', 'd', 'a'};
uint8_t magicPos = 0;
uint8_t frameHi = 0;
uint8_t frameLo = 0;
uint16_t frameBytesRemaining = 0;
uint16_t frameByteIndex = 0;

bool openRGBActive = false;
bool noxxAck = false;
bool hostNegotiating = false;
uint32_t lastHandshakeMs = 0;
uint16_t frameCRC = 0xFFFF;
uint32_t lastOpenRGBFrameMs = 0;
uint32_t lastSerialByteMs = 0;

void resetSerialParser() {
  serialState = SEEK_MAGIC;
  magicPos = 0;
  frameBytesRemaining = 0;
  frameByteIndex = 0;
}

void selectFallbackMode(uint8_t mode) {
  fallbackMode = mode;
  christmasFirstFrame = true;
  Serial.print(F("MODE="));
  Serial.println(fallbackMode);
}

void processSerialByte(uint8_t c) {
  switch (serialState) {
    case SEEK_MAGIC:
      // Optional Noxx extension. Plain Adalight and M0..M4 remain compatible.
      // Host sends the next frame only AFTER ACK, hence never during show().
      if (magicPos == 0 && c == 'N') {
        noxxAck = true;
        hostNegotiating = true;
        lastHandshakeMs = millis();
        Serial.println(F("NOXX2 ACK CRC16"));
        return;
      }
      if (magicPos == 0 && c == 'B' && noxxAck) {
        serialState = READ_BAUD_COMMAND;
        return;
      }
      // Commande locale : M0 à M4 et M7
      if (magicPos == 0 && c == 'M') {
        serialState = READ_MODE_COMMAND;
        return;
      }

      if (c == adalightMagic[magicPos]) {
        magicPos++;
        if (magicPos == sizeof(adalightMagic)) {
          magicPos = 0;
          serialState = READ_HI;
        }
      } else {
        // Permet de resynchroniser immédiatement si on reçoit un nouveau 'A'
        magicPos = (c == adalightMagic[0]) ? 1 : 0;
      }
      break;

    case READ_HI:
      frameHi = c;
      serialState = READ_LO;
      break;

    case READ_LO:
      frameLo = c;
      serialState = READ_CHECKSUM;
      break;

    case READ_CHECKSUM:
      if (c == (uint8_t)(frameHi ^ frameLo ^ 0x55)) {
        uint16_t headerCount = ((uint16_t)frameHi << 8) | frameLo;

        // OpenRGB envoie le nombre EXACT de LEDs dans l'en-tête Adalight,
        // alors que l'Adalight historique envoie (nombre de LEDs - 1).
        // On accepte les deux variantes.
        uint32_t ledCount;
        if (headerCount == NUM_LEDS) {
          ledCount = headerCount;          // OpenRGB
        } else {
          ledCount = (uint32_t)headerCount + 1UL; // Adalight standard
        }

        frameBytesRemaining = ledCount * 3UL;
        frameByteIndex = 0;
        frameCRC = 0xFFFF;
        if (ledCount == 0 || ledCount > NUM_LEDS) {
          resetSerialParser();
          return;
        }

        // Si OpenRGB envoie moins de 150 LED, le reste sera noir.
        fill_solid(leds, NUM_LEDS, CRGB::Black);
        serialState = READ_DATA;
      } else {
        resetSerialParser();
      }
      break;

    case READ_DATA: {
      frameCRC = _crc_xmodem_update(frameCRC, c);
      uint8_t *raw = reinterpret_cast<uint8_t *>(leds);

      if (frameByteIndex < (uint32_t)NUM_LEDS * 3UL) {
        raw[frameByteIndex] = c; // Adalight transmet R,G,B
      }

      frameByteIndex++;

      if (frameBytesRemaining > 0) {
        frameBytesRemaining--;
      }

      if (frameBytesRemaining == 0) {
        FastLED.show();

        openRGBActive = true;
        fallbackMode = CHRISTMAS_FALLBACK_MODE;
        hostNegotiating = false;
        lastOpenRGBFrameMs = millis();
        if (noxxAck) {
          Serial.write('N'); Serial.write('X'); Serial.write('A');
          Serial.write((uint8_t)(frameCRC >> 8));
          Serial.write((uint8_t)frameCRC);
        }
        resetSerialParser();
      }
      break;
    }

    case READ_MODE_COMMAND:
      if ((c >= '0' && c <= '4') || c == '7') {
        openRGBActive = false;
        hostNegotiating = false;
        selectFallbackMode(c - '0');
      }
      resetSerialParser();
      break;

    case READ_BAUD_COMMAND: {
      uint32_t baud = 0;
      if (c == '0') baud = 115200UL;
      if (c == '1') baud = 500000UL;
      if (c == '2') baud = 1000000UL;
      if (c == '3') baud = 2000000UL;
      if (baud) {
        Serial.println(F("BAUD"));
        Serial.flush(); // handshake only; never per RGB frame
        delay(30);
        Serial.end();
        Serial.begin(baud);
        hostNegotiating = true;
        lastHandshakeMs = millis();
      }
      resetSerialParser();
      break;
    }
  }
}

void processSerial() {
  // On vide tout le buffer avant de refaire un FastLED.show().
  // Important avec 150 WS2812B et FASTLED_ALLOW_INTERRUPTS=0.
  bool received = false;
  while (Serial.available() > 0) {
    received = true;
    processSerialByte((uint8_t)Serial.read());
  }

  uint32_t now = millis();
  if (received) lastSerialByteMs = now;

  // Trame Adalight interrompue : on abandonne proprement la réception.
  if ((serialState != SEEK_MAGIC || magicPos != 0) &&
      (now - lastSerialByteMs) > PARTIAL_FRAME_TIMEOUT_MS) {
    resetSerialParser();
  }

  // OpenRGB ne transmet plus : retour automatique à l'effet autonome.
  if (openRGBActive && (now - lastOpenRGBFrameMs) > OPENRGB_TIMEOUT_MS) {
    openRGBActive = false;
    christmasFirstFrame = true;
  }
  if (hostNegotiating && now - lastHandshakeMs >= HANDSHAKE_GRACE_MS) {
    hostNegotiating = false;
  }
}

// ============================================================
// SETUP / LOOP
// ============================================================
void setup() {
  FastLED.addLeds<LED_TYPE, DATA_PIN, COLOR_ORDER>(leds, NUM_LEDS)
         .setCorrection(TypicalLEDStrip);
  FastLED.setMaxPowerInVoltsAndMilliamps(5, MAX_POWER_MILLIAMPS);

  TCCR1A = 0;
  TCCR1B = _BV(CS11) | _BV(CS10);
  christmasTimer = TCNT1;

  Serial.begin(SERIAL_BAUD);

  // ACK standard Adalight
  Serial.print(F("Ada\n"));
}

void loop() {
  static uint32_t slow_clock = 0;
  static uint32_t last_ms = 0;

  uint32_t ms = millis();

  if (ms - last_ms >= 3) {
    slow_clock++;
    last_ms = ms;
  }

  processSerial();
  const uint16_t ticks = TCNT1;
  const uint16_t elapsed = ticks - christmasTimer;
  christmasTimer = ticks;
  christmasBasePhase += (uint32_t)elapsed * 1275UL;      // 19 palette slots/s
  christmasSparklePhase += (uint32_t)elapsed * 3555UL;   // 1.3 radians/s

  // Une trame OpenRGB est en cours de réception :
  // ne pas bloquer l'UART avec FastLED.show().
  if (serialState != SEEK_MAGIC || magicPos != 0) {
    return;
  }

  // Tant qu'OpenRGB envoie des trames, ses couleurs restent prioritaires.
  if (openRGBActive || hostNegotiating) {
    return;
  }

  if (fallbackMode == CHRISTMAS_FALLBACK_MODE) {
    if (!christmasFirstFrame && (uint16_t)(ticks - lastChristmasDisplay) < CHRISTMAS_INTERVAL_TICKS) return;
    renderChristmas(leds, christmasBasePhase >> 16, christmasSparklePhase);
    // UART stayed enabled during rendering. If the host has started talking,
    // let the next loop drain it before a WS2812 burst can mask interrupts.
    if (Serial.available() == 0) {
      FastLED.show();
      lastChristmasDisplay = ticks;
      christmasFirstFrame = false;
    }
    return;
  }

  // --- EXÉCUTION DU MODE AUTONOME ---
  if (fallbackMode == 2) {
    server_rack_logic();
  } else if (fallbackMode == 3) {
    cyberpunk_logic();
  } else if (fallbackMode == 4) {
    matrix_logic();
  } else {
    organic_logic(slow_clock);
  }

  // --- SÉCURITÉS COULEURS ORIGINALES ---
  for (int i = 0; i < NUM_LEDS; i++) {
    if (fallbackMode == 0) {
      leds[i].b = 0;
      // Uniquement le rendu autonome : aucune atténuation des frames Adalight.
      leds[i].nscale8_video(FALLBACK_FIRE_BRIGHTNESS);
    }

    if (fallbackMode == 1) {
      leds[i].r = 0;
      leds[i].b = 0;
    }
  }

  FastLED.show();
}

// ==========================================
// MODE : MATRIX DIGITAL RAIN (4)
// ==========================================
void matrix_logic() {
  const uint8_t MAX_DROPS = 6;
  static int drop_pos[MAX_DROPS];
  static bool drop_active[MAX_DROPS] = {false};
  static uint8_t drop_speed[MAX_DROPS];
  static uint32_t last_move_ms[MAX_DROPS];

  uint32_t ms = millis();

  EVERY_N_MILLISECONDS(150) {
    if (random8() > 100) {
      for (int d = 0; d < MAX_DROPS; d++) {
        if (!drop_active[d]) {
          drop_active[d] = true;
          drop_pos[d] = NUM_LEDS - 1;
          drop_speed[d] = random8(20, 60);
          last_move_ms[d] = ms;
          break;
        }
      }
    }
  }

  for (int i = 0; i < NUM_LEDS; i++) {
    if (leds[i].r > 0 || leds[i].b > 0) {
      leds[i] = CRGB(0, leds[i].g, 0);
    }
    leds[i].fadeToBlackBy(45);
  }

  for (int d = 0; d < MAX_DROPS; d++) {
    if (drop_active[d]) {
      if (ms - last_move_ms[d] > drop_speed[d]) {
        drop_pos[d]--;
        last_move_ms[d] = ms;

        if (drop_pos[d] < 0) {
          drop_active[d] = false;
        }
      }

      if (drop_active[d]) {
        leds[drop_pos[d]] = CRGB(150, 255, 150);
      }
    }
  }
}

// ==========================================
// MODE : CYBERPUNK / SYNTHWAVE (3)
// ==========================================
void cyberpunk_logic() {
  uint8_t pulse = beatsin8(10, 20, 50);
  fill_solid(leds, NUM_LEDS, CRGB(pulse, 0, pulse + 30));

  const uint8_t MAX_SPARKS = 2;
  static int32_t spark_pos[MAX_SPARKS];
  static int32_t spark_vel[MAX_SPARKS];
  static int32_t spark_len[MAX_SPARKS];
  static bool spark_active[MAX_SPARKS] = {false, false};

  EVERY_N_MILLISECONDS(250) {
    if (random8() > 160) {
      for (int s = 0; s < MAX_SPARKS; s++) {
        if (!spark_active[s]) {
          spark_active[s] = true;
          spark_len[s] = random8(5, 16);

          if (random8() > 128) {
            spark_pos[s] = -(int32_t)spark_len[s] * 256L;
            spark_vel[s] = random16(30, 100);
          } else {
            spark_pos[s] = (NUM_LEDS * 256L) + (spark_len[s] * 256L);
            spark_vel[s] = -(int32_t)random16(30, 100);
          }
          break;
        }
      }
    }
  }

  for (int s = 0; s < MAX_SPARKS; s++) {
    if (spark_active[s]) {
      spark_pos[s] += spark_vel[s];

      if (spark_pos[s] > (NUM_LEDS + 20L) * 256L ||
          spark_pos[s] < -20L * 256L) {
        spark_active[s] = false;
      }

      int32_t half_len = (spark_len[s] * 256L) / 2L;

      for (int i = 0; i < NUM_LEDS; i++) {
        int32_t dist = abs((int32_t)(i * 256L) - spark_pos[s]);

        if (dist < half_len) {
          uint8_t b = map(dist, 0, half_len, 255, 0);
          b = dim8_video(b);

          leds[i] += CRGB(0, b / 2, b);

          if (dist < 256L) {
            leds[i] += CRGB(b / 3, b / 3, b / 3);
          }
        }
      }
    }
  }

  EVERY_N_MILLISECONDS(200) {
    if (random8() > 248) {
      int target = random16(NUM_LEDS);
      leds[target] += CRGB(150, 0, 80);
    }
  }
}

// ==========================================
// MODE : SERVER RACK
// ==========================================
void server_rack_logic() {
  uint32_t ms = millis();

  static uint8_t flash_bright[NUM_LEDS];
  static uint8_t flash_color[NUM_LEDS];

  for (int i = 0; i < NUM_LEDS; i++) {
    uint8_t pales = triwave8(i * 15 + (ms / 4));
    leds[i] = CRGB(10, 10, 12);

    if (pales > 220) {
      uint8_t bright = map(pales, 220, 255, 0, 30);
      leds[i] += CRGB(bright, bright, bright + 2);
    }
  }

  EVERY_N_MILLISECONDS(40) {
    if (random8() > 180) {
      int target = random16(NUM_LEDS);
      flash_bright[target] = 255;
      flash_color[target] = (random8() > 230) ? 1 : 0;
    }
  }

  for (int i = 0; i < NUM_LEDS; i++) {
    if (flash_bright[i] > 0) {
      if (flash_color[i] == 1) {
        leds[i] = CRGB(flash_bright[i], 0, 0);
      } else {
        leds[i] = CRGB(0, flash_bright[i], 0);
      }

      flash_bright[i] = qsub8(flash_bright[i], 12);
    }
  }
}

// ==========================================
// MODES : FEU (0) & NATURE (1)
// ==========================================
void organic_logic(uint32_t ms) {
  (void)ms;

  static uint16_t sCI1, sCI2, sCI3;
  CRGBPalette16 p1;

  if (fallbackMode == 0) {
    CRGB n = 0;
    CRGB r = 0xFF0000;
    CRGB o = 0xFF4400;
    CRGB j = 0xFFCC00;

    p1 = CRGBPalette16(
      n, r, o, j,
      r, n, r, o,
      r, o, j, r,
      n, r, o, n
    );

    fill_solid(leds, NUM_LEDS, CRGB(20, 0, 0));
  } else {
    CRGB n = 0;
    CRGB v1 = 0x004400;
    CRGB v2 = 0x008800;
    CRGB v3 = 0x00FF00;

    p1 = CRGBPalette16(
      n, v1, v2, v3,
      v1, n, v1, v2,
      v1, v2, v3, v1,
      n, v1, v2, n
    );

    fill_solid(leds, NUM_LEDS, CRGB(0, 15, 0));
  }

  const uint8_t speedDivisor = (fallbackMode == 0) ? FALLBACK_FIRE_SPEED_DIVISOR : 1;
  sCI1 += beatsin88(1011, 10, 13) / speedDivisor;
  sCI2 -= beatsin88(777, 8, 11) / speedDivisor;
  sCI3 -= beatsin88(501, 5, 7) / speedDivisor;

  render_layer(p1, sCI1, 20 * 256, 100, 0 - beat16(301));
  render_layer(p1, sCI2, 15 * 256, 80, beat16(401));
  render_layer(p1, sCI3, 10 * 256, 40, 0 - beat16(503));
}

void render_layer(
  CRGBPalette16 p,
  uint16_t cistart,
  uint16_t wavescale,
  uint8_t bri,
  uint16_t ioff
) {
  // Décalage temporel commun, appliqué une seule fois. Le profil spatial
  // accumulé reste fixe pour éviter une accélération vers la fin du bandeau.
  uint16_t ci = cistart + ioff;
  uint16_t waveangle = 0;
  uint16_t wavescale_half = (wavescale / 2) + 20;

  for (uint16_t i = 0; i < NUM_LEDS; i++) {
    waveangle += 150;

    uint16_t s16 = sin16(waveangle) + 32768;
    ci += scale16(s16, wavescale_half) + wavescale_half;

    uint8_t sindex8 = scale16(sin16(ci) + 32768, 240);

    leds[i] += ColorFromPalette(
      p,
      sindex8,
      bri,
      LINEARBLEND
    );
  }
}
