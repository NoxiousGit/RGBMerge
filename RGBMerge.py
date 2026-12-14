#!/usr/bin/env python3
# RGBMerge
# Effets sur un seul champ temporel.
# Layered waves draw on FastLED's Pacifica example. See third_party/FastLED-MIT.txt.
# Arduino : liaison série Adalight directe. Autres périphériques : SDK OpenRGB.

import argparse
import ctypes
from ctypes import wintypes
import json
import logging
from logging.handlers import RotatingFileHandler
from queue import Empty, SimpleQueue
import sys
import math
import os
import random
import socket
import struct
import threading
import time
import traceback
import atexit
import hashlib
from pathlib import Path
import tkinter as tk
from tkinter import ttk

try:
    import pystray
    from PIL import Image, ImageDraw
except ImportError:
    pystray = None
    Image = None
    ImageDraw = None

try:
    from openrgb.utils import RGBColor
except ImportError:
    raise SystemExit(
        "\nModule manquant : openrgb-python\n"
        "Installe les dépendances : python -m pip install -r requirements.txt\n"
    )

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    raise SystemExit(
        "\nModule manquant : pyserial\n"
        "Installe les dépendances : python -m pip install -r requirements.txt\n"
    )

APP_DIR = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
def profile_paths(env):
    base = Path(env.get("LOCALAPPDATA", Path.home()))
    custom = env.get("RGBMERGE_DATA_DIR") or env.get("NOXXRGB_DATA_DIR")
    if custom:
        directory = Path(custom).expanduser().resolve()
        return directory, directory
    return base / "RGBMerge", base / "NoxxRGB"


def migrate_profile(directory, legacy):
    """Import missing files only, under the single-instance lock on Windows."""
    import tempfile
    directory.mkdir(parents=True, exist_ok=True)
    for suffix in ("config.json", "state.json"):
        target = directory / ("RGBMerge_" + suffix)
        source = legacy / ("NoxxRGB_" + suffix)
        if target.exists() or not source.is_file():
            continue
        raw = source.read_bytes()
        if not isinstance(json.loads(raw.decode("utf-8-sig")), dict):
            raise ValueError(f"Profil invalide : {source}")
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temp:
            path = Path(temp.name)
        try:
            path.write_bytes(raw)
            if os.name == "nt":
                path.rename(target)  # Windows refuses an existing destination.
            else:
                os.link(path, target)
        except FileExistsError:
            pass
        finally:
            path.unlink(missing_ok=True)


DATA_DIR, LEGACY_DIR = profile_paths(os.environ)
CONFIG_PATH = DATA_DIR / "RGBMerge_config.json"
STATE_PATH = DATA_DIR / "RGBMerge_state.json"
LOG_PATH = DATA_DIR / "RGBMerge.log"
LOGGER = logging.getLogger("rgbmerge")
LOGGER.addHandler(logging.NullHandler())

CHRISTMAS_MODE = 7
MODE_NAMES = {
    0: "FEU",
    1: "NATURE",
    2: "SERVER RACK",
    3: "CYBERPUNK",
    4: "MATRIX",
    5: "ARCTIC",
    6: "THERMIQUE CPU",
    CHRISTMAS_MODE: "NOËL",
}

DEFAULT_CONFIG = {
    "openrgb_host": "127.0.0.1",
    "openrgb_port": 6742,
    "arduino_port": "",
    "arduino_vid": "2341",
    "arduino_pid": "0043",
    "arduino_baud": 1000000,
    "arduino_leds": 150,
    "arduino_open_delay_s": 2.0,
    "arduino_tx_buffer": 4096,
    "arduino_serial_number": "",
    "adalight_exact_count": False,
    "pf360_device_contains": "",
    "openrgb_required_devices": [],
    "temperature_reactive": {},
    "windows_power": {},
    "arctic_device_intensity": {},
    "temperature_helper_dir": "",
    "openrgb_rescan_backoff_s": [2, 4, 8, 12],
    "pf360_zone_contains": "",
    "pf360_leds": 8,
    "extra_device_contains": ["*"],
    "razer_blue_failed_keys": {"keys": []},
    "fps": 20,
    "default_mode": 5,
    "simulation_fps": 120,
    "arduino_fps": 60,
    "openrgb_fps": 30,
    "fastled_reference_fps": 200,
    "match_fastled_correction_on_pf360": True,
    "match_fastled_correction_on_mainboard": True,
    "mainboard_follow_pf360_visible_color": True,
    "resume_rearm_gap_s": 3.0,
    "openrgb_hotplug_rescan": False,
    "openrgb_hotplug_poll_s": 0.75,
    "openrgb_hotplug_debounce_s": 0.80,
    "openrgb_rescan_settle_s": 1.25
}


def log(msg):
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {msg}"
    if sys.stdout is not None:
        print(line, flush=True)
    LOGGER.info(line)


def load_json(path, default):
    try:
        if path.exists():
            with path.open("r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("Objet JSON attendu")
            for key, value in default.items():
                if key in data and type(data[key]) is not type(value):
                    if type(value) is float and type(data[key]) is int:
                        continue
                    if key in ("arduino_vid", "arduino_pid") and type(data[key]) is int:
                        continue
                    log(f"Paramètre ignoré (type invalide) : {key}")
                    del data[key]
            return {**default, **data}
    except Exception as exc:
        log(f"Lecture config impossible: {exc}")
    return dict(default)


def save_json(path, data):
    try:
        temporary = path.with_suffix(path.suffix + '.tmp')
        with temporary.open("w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        temporary.replace(path)
    except Exception as exc:
        log(f"Sauvegarde impossible: {exc}")


def read_config():
    CONFIG = load_json(CONFIG_PATH, DEFAULT_CONFIG)
    if CONFIG["default_mode"] not in MODE_NAMES:
        CONFIG["default_mode"] = DEFAULT_CONFIG["default_mode"]
    if not 1 <= CONFIG["arduino_leds"] <= 4096:
        CONFIG["arduino_leds"] = DEFAULT_CONFIG["arduino_leds"]
    return CONFIG


CONFIG = dict(DEFAULT_CONFIG) if __name__ == "__main__" else read_config()


def clamp8(v):
    return max(0, min(255, int(v)))


def add_rgb(a, b):
    return (
        clamp8(a[0] + b[0]),
        clamp8(a[1] + b[1]),
        clamp8(a[2] + b[2]),
    )


def triwave8(x):
    x = int(x) & 0xFF
    return x * 2 if x < 128 else (255 - x) * 2


def sin16(angle):
    return int(math.sin((int(angle) & 0xFFFF) * (2.0 * math.pi / 65536.0)) * 32767.0)


def scale16(i, scale):
    return (int(i) * int(scale)) >> 16


def beat16_q88(q88_bpm, t):
    bpm = q88_bpm / 256.0
    return int((t * bpm / 60.0 * 65536.0)) & 0xFFFF


def beatsin(t, bpm, lo, hi):
    x = (math.sin(2.0 * math.pi * (bpm / 60.0) * t) + 1.0) * 0.5
    return lo + (hi - lo) * x


def beatsin88(t, q88_bpm, lo, hi):
    return beatsin(t, q88_bpm / 256.0, lo, hi)


def dim8_video(v):
    v = clamp8(v)
    if v == 0:
        return 0
    return clamp8(((v * v) >> 8) + 1)


def palette_color(palette, index8, brightness):
    idx = int(index8) & 0xFF
    slot = (idx >> 4) & 0x0F
    frac = (idx & 0x0F) / 16.0
    a = palette[slot]
    b = palette[(slot + 1) & 0x0F]
    r = a[0] + (b[0] - a[0]) * frac
    g = a[1] + (b[1] - a[1]) * frac
    bl = a[2] + (b[2] - a[2]) * frac
    k = brightness / 255.0
    return (clamp8(r * k), clamp8(g * k), clamp8(bl * k))


def christmas_palette():
    """Une période rouge et sapin, avec un passage doux par des tons sombres."""
    colors = []
    for index in range(256):
        wave = math.sin(math.tau * index / 256)
        if wave >= 0:
            colors.append((6 + int(145 * wave), 2, 0))
        else:
            strength = -wave
            colors.append((int(6 * (1 - strength)), 2 + int(131 * strength), 0))
    return tuple(colors)


CHRISTMAS_PALETTE = christmas_palette()


class EffectsEngine:
    def __init__(self, num_leds=150):
        self.n = num_leds
        self.mode = 5
        self.soft_resampling = False
        self.fire_time = 0.0
        self.ref_fps = float(CONFIG.get("fastled_reference_fps", 200))

        self.sci1 = 0.0
        self.sci2 = 0.0
        self.sci3 = 0.0

        self.sparks = []
        self.cyber_spawn_clock = 0.0
        self.cyber_flash_clock = 0.0

        self.server_flash = [0.0] * self.n
        self.server_flash_color = [0] * self.n
        self.server_event_clock = 0.0

        self.matrix_green = [0.0] * self.n
        self.matrix_drops = []
        self.matrix_spawn_clock = 0.0
        # Deux nappes sur le bandeau, avec des ampoules fixes et déphasées.
        self.christmas_positions = tuple(i * 480 / max(1, self.n - 1) for i in range(self.n))
        self.christmas_bulbs = tuple(
            (round((i + 0.5) * self.n / 13 - 0.5), i * 2.39996,
             (202, 128, 20) if i % 4 else (223, 195, 120))
            for i in range(13)
        ) if self.n >= 24 else ()

    def set_mode(self, mode):
        mode = int(mode)
        if mode == self.mode:
            return
        self.mode = mode
        self.soft_resampling = mode == CHRISTMAS_MODE

        # Remise à zéro des états transitoires pour un changement propre.
        self.sparks.clear()
        self.cyber_spawn_clock = 0.0
        self.cyber_flash_clock = 0.0
        self.server_flash = [0.0] * self.n
        self.server_event_clock = 0.0
        self.matrix_green = [0.0] * self.n
        self.matrix_drops.clear()
        self.matrix_spawn_clock = 0.0

    def frame(self, now, dt, thermal=None):
        if self.mode == 5:
            return self.arctic(now)
        if self.mode == 6:
            if thermal is None or not thermal.fire_active:
                return self.arctic(now)
            speed = thermal.speed_multiplier if thermal else 1.0
            self.fire_time += max(0, dt) * speed
            return self.organic(self.fire_time, dt * speed, nature=False, heat=thermal.heat)
        if self.mode == CHRISTMAS_MODE:
            return self.christmas(now)
        if self.mode == 0:
            return self.organic(now, dt, nature=False)
        if self.mode == 1:
            return self.organic(now, dt, nature=True)
        if self.mode == 2:
            return self.server_rack(now, dt)
        if self.mode == 4:
            return self.matrix(now, dt)
        return self.cyberpunk(now, dt)

    def christmas(self, now):
        phase = now * 19 % 256
        frame = [CHRISTMAS_PALETTE[int(position + phase) & 255]
                 for position in self.christmas_positions]
        # Les scintillements montent et redescendent progressivement, sans aléa
        # par frame. Une reconnexion retrouve la guirlande à sa phase courante.
        for center, offset, (warm_r, warm_g, warm_b) in self.christmas_bulbs:
            envelope = (0.5 + 0.5 * math.sin(now * 1.3 + offset)) ** 12
            if envelope < 0.015:
                continue
            for led in range(max(0, center - 1), min(self.n, center + 2)):
                strength = envelope * (0.68 if led == center else 0.19)
                r, g, b = frame[led]
                frame[led] = (int(r + (warm_r - r) * strength),
                              int(g + (warm_g - g) * strength),
                              int(b + (warm_b - b) * strength))
        return frame

    def arctic(self, now):
        # One spatial/time field, resampled for every output device.
        midnight, ice, pale = (4, 17, 31), (77, 190, 255), (142, 220, 255)
        white, silver, intense = (244, 250, 255), (170, 184, 200), (12, 75, 255)
        def mix(a, b, k):
            return tuple(a[j] + (b[j]-a[j])*k for j in range(3))
        frame = []
        for i in range(self.n):
            x = i / max(1, self.n-1)
            # Static spatial warp, common temporal phase. Putting time inside
            # the nested sine would make the local phase velocity depend on x.
            sheet = (0.5 + 0.5*math.sin(x*8.0 + 0.6*math.sin(x*3.0) - now*0.27))**2
            sheen = (0.5 + 0.5*math.sin(x*19.0 + now*0.19))**18
            vein = 0.10*(0.5 + 0.5*math.sin(x*26.0 - now*0.13))**10
            rgb = mix(midnight, ice, 0.08 + 0.48*sheet)
            rgb = mix(rgb, pale, 0.16*sheet)
            rgb = mix(rgb, mix(silver, white, sheen), 0.36*sheen)
            rgb = mix(rgb, intense, vein)
            frame.append(tuple(clamp8(c) for c in rgb))
        return frame

    def render_layer(self, frame, palette, cistart, wavescale, bri, ioff):
        # Apply the temporal offset once to the whole layer. The accumulated
        # spatial profile must stay time-independent, or later LEDs run faster.
        ci = (int(cistart) + int(ioff)) & 0xFFFF
        waveangle = 0
        wavescale_half = (wavescale // 2) + 20

        for i in range(self.n):
            waveangle = (waveangle + 150) & 0xFFFF
            s16 = sin16(waveangle) + 32768
            ci = (ci + scale16(s16, wavescale_half) + wavescale_half) & 0xFFFF
            sindex8 = scale16(sin16(ci) + 32768, 240)
            frame[i] = add_rgb(frame[i], palette_color(palette, sindex8, bri))

    def organic(self, now, dt, nature, heat=0.0):
        # Les incréments du sketch Arduino dépendent de sa boucle.
        # On les remet à l'échelle dans le temps pour conserver le mouvement.
        def integral(q88, lo, hi):
            omega = 2 * math.pi * (q88 / 256.0) / 60.0
            return ((lo+hi)*0.5*dt + (hi-lo)*0.5 *
                    (math.cos(omega*(now-dt))-math.cos(omega*now))/omega)
        self.sci1 = (self.sci1 + integral(1011, 10, 13)*self.ref_fps) % 65536
        self.sci2 = (self.sci2 - integral(777, 8, 11)*self.ref_fps) % 65536
        self.sci3 = (self.sci3 - integral(501, 5, 7)*self.ref_fps) % 65536

        if not nature:
            n = (0, 0, 0)
            r = (255, 0, 0)
            o = (255, 68, 0)
            j = (255, 204, 0)
            palette = [n, r, o, j, r, n, r, o, r, o, j, r, n, r, o, n]
            frame = [(20, 0, 0) for _ in range(self.n)]
        else:
            n = (0, 0, 0)
            v1 = (0, 68, 0)
            v2 = (0, 136, 0)
            v3 = (0, 255, 0)
            palette = [n, v1, v2, v3, v1, n, v1, v2, v1, v2, v3, v1, n, v1, v2, n]
            frame = [(0, 15, 0) for _ in range(self.n)]

        self.render_layer(frame, palette, self.sci1, 20 * 256, 100, -beat16_q88(301, now))
        self.render_layer(frame, palette, self.sci2, 15 * 256, 80, beat16_q88(401, now))
        agitation = int(heat * 600 * math.sin(now * 1.7))
        self.render_layer(frame, palette, self.sci3, 10 * 256, 40, -beat16_q88(503, now) + agitation)

        if not nature:
            # Same fire engine: more yellow in the hottest highlights, no
            # white brightness flash and no global gain change.
            hot_frame = []
            for i, (r, g, b) in enumerate(frame):
                spark = heat * (0.5 + 0.5*math.sin(i*1.73 + now*4.1))**48
                spark *= (0.5 + 0.5*math.sin(i*0.27-now*0.63))**8
                hot_frame.append((clamp8(r + 12*spark),
                                  clamp8(g + heat*0.15*max(0, r-g) + 25*spark), 0))
            return hot_frame
        return [(0, g, 0) for (r, g, b) in frame]

    def cyberpunk(self, now, dt):
        pulse = int(beatsin(now, 10, 20, 50))
        frame = [(pulse, 0, clamp8(pulse + 30)) for _ in range(self.n)]

        self.cyber_spawn_clock += dt
        while self.cyber_spawn_clock >= 0.250:
            self.cyber_spawn_clock -= 0.250
            if random.randrange(256) > 160 and len(self.sparks) < 2:
                length = random.randrange(5, 16)
                speed_fp = random.randrange(30, 100)
                speed_led_s = (speed_fp / 256.0) * self.ref_fps

                if random.randrange(256) > 128:
                    pos = -float(length)
                    vel = speed_led_s
                else:
                    pos = float(self.n + length)
                    vel = -speed_led_s

                self.sparks.append({"pos": pos, "vel": vel, "len": length})

        living = []
        for s in self.sparks:
            s["pos"] += s["vel"] * dt
            if -20.0 <= s["pos"] <= self.n + 20.0:
                living.append(s)

                half_len = s["len"] / 2.0
                for i in range(self.n):
                    dist = abs(i - s["pos"])
                    if dist < half_len:
                        raw = 255.0 * (1.0 - dist / half_len)
                        b = dim8_video(raw)
                        frame[i] = add_rgb(frame[i], (0, b // 2, b))
                        if dist < 1.0:
                            frame[i] = add_rgb(frame[i], (b // 3, b // 3, b // 3))
        self.sparks = living

        self.cyber_flash_clock += dt
        while self.cyber_flash_clock >= 0.200:
            self.cyber_flash_clock -= 0.200
            if random.randrange(256) > 248:
                target = random.randrange(self.n)
                frame[target] = add_rgb(frame[target], (150, 0, 80))

        return frame

    def server_rack(self, now, dt):
        ms = now * 1000.0
        frame = []

        for i in range(self.n):
            pales = triwave8(i * 15 + int(ms / 4.0))
            rgb = (10, 10, 12)
            if pales > 220:
                bright = int((pales - 220) * 30 / 35)
                rgb = add_rgb(rgb, (bright, bright, bright + 2))
            frame.append(rgb)

        self.server_event_clock += dt
        while self.server_event_clock >= 0.040:
            self.server_event_clock -= 0.040
            if random.randrange(256) > 180:
                target = random.randrange(self.n)
                self.server_flash[target] = 255.0
                self.server_flash_color[target] = 1 if random.randrange(256) > 230 else 0

        # qsub8(..., 12) à ~200 boucles/s sur l'Arduino d'origine.
        decay = 12.0 * self.ref_fps * dt

        for i in range(self.n):
            bright = self.server_flash[i]
            if bright > 0:
                b = clamp8(bright)
                if self.server_flash_color[i] == 1:
                    frame[i] = (b, 0, 0)
                else:
                    frame[i] = (0, b, 0)
                self.server_flash[i] = max(0.0, bright - decay)

        return frame

    def matrix(self, now, dt):
        self.matrix_spawn_clock += dt
        while self.matrix_spawn_clock >= 0.150:
            self.matrix_spawn_clock -= 0.150
            if random.randrange(256) > 100 and len(self.matrix_drops) < 6:
                self.matrix_drops.append({
                    "pos": self.n - 1,
                    "speed": random.randrange(20, 60) / 1000.0,
                    "acc": 0.0
                })

        # fadeToBlackBy(45), remis à l'échelle depuis la boucle FastLED.
        base_factor = (255.0 - 45.0) / 255.0
        fade_factor = base_factor ** max(0.0, self.ref_fps * dt)
        self.matrix_green = [g * fade_factor for g in self.matrix_green]

        living = []
        heads = set()

        for d in self.matrix_drops:
            d["acc"] += dt
            while d["acc"] >= d["speed"]:
                d["acc"] -= d["speed"]
                d["pos"] -= 1

            if d["pos"] >= 0:
                living.append(d)
                heads.add(d["pos"])
                self.matrix_green[d["pos"]] = 255.0

        self.matrix_drops = living

        frame = []
        for i in range(self.n):
            if i in heads:
                frame.append((150, 255, 150))
            else:
                frame.append((0, clamp8(self.matrix_green[i]), 0))
        return frame


def resample(frame, count):
    count = int(count)
    if count <= 0:
        return []
    if count == len(frame):
        return list(frame)
    if count == 1:
        return [frame[len(frame) // 2]]
    last = len(frame) - 1
    return [frame[round(i * last / (count - 1))] for i in range(count)]


def resample_christmas(frame, count):
    """Lisse les ampoules ponctuelles sur les petits périphériques."""
    if count <= 0 or count >= 24 or count >= len(frame):
        return resample(frame, count)
    colors = []
    for i in range(count):
        bin_start = i * len(frame) // count
        bin_end = (i + 1) * len(frame) // count
        # Une seule LED suit la couleur locale, sans moyenner toute la guirlande.
        width = min(bin_end - bin_start, max(1, len(frame) // 8))
        start = (bin_start + bin_end - width) // 2
        end = start + width
        segment = frame[start:end]
        colors.append(tuple(sum(channel) // len(segment) for channel in zip(*segment)))
    return colors


def fastled_typical_correction(frame):
    # FastLED TypicalLEDStrip / TypicalSMD5050 ≈ 0xFFB0F0
    return [
        (r, clamp8(g * 176 / 255.0), clamp8(b * 240 / 255.0))
        for r, g, b in frame
    ]


from noxx_serial import SerialOutput
from noxx_openrgb import SDKClient, identity, is_razer
from noxx_runtime import Runtime
from noxx_keyboard import resolve_mask, apply_mask, enhance_arctic


class DirectArduinoBridge(SerialOutput):
    def __init__(self):
        super().__init__(CONFIG, resample, log)


class PhysicalHIDWatcher:
    """Détecte les branchements/débranchements HID physiques sous Windows.

    OpenRGB ne rescane pas automatiquement tous les contrôleurs USB/HID.
    On surveille donc uniquement la topologie Raw Input contenant de vrais
    VID/PID USB. Les périphériques RDP/virtuels sont ainsi largement ignorés.
    Aucun module Python supplémentaire n'est nécessaire.
    """

    RIDI_DEVICENAME = 0x20000007

    class RAWINPUTDEVICELIST(ctypes.Structure):
        _fields_ = [
            ("hDevice", wintypes.HANDLE),
            ("dwType", wintypes.DWORD),
        ]

    def __init__(self):
        self.last_snapshot = None
        self.available = os.name == "nt"
        self._get_list = None
        self._get_info = None

        if not self.available:
            return

        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            self._get_list = user32.GetRawInputDeviceList
            self._get_list.argtypes = [
                ctypes.POINTER(self.RAWINPUTDEVICELIST),
                ctypes.POINTER(wintypes.UINT),
                wintypes.UINT,
            ]
            self._get_list.restype = wintypes.UINT

            self._get_info = user32.GetRawInputDeviceInfoW
            self._get_info.argtypes = [
                wintypes.HANDLE,
                wintypes.UINT,
                wintypes.LPVOID,
                ctypes.POINTER(wintypes.UINT),
            ]
            self._get_info.restype = wintypes.UINT
        except Exception as exc:
            self.available = False
            log(f"Surveillance HID indisponible: {exc}")

    def snapshot(self):
        if not self.available or self._get_list is None or self._get_info is None:
            return None

        count = wintypes.UINT(0)
        entry_size = ctypes.sizeof(self.RAWINPUTDEVICELIST)
        invalid = 0xFFFFFFFF

        result = self._get_list(None, ctypes.byref(count), entry_size)
        if result == invalid:
            return None
        if count.value == 0:
            return frozenset()

        devices = (self.RAWINPUTDEVICELIST * count.value)()
        result = self._get_list(devices, ctypes.byref(count), entry_size)
        if result == invalid:
            return None

        names = set()
        for item in devices[: int(result)]:
            chars = wintypes.UINT(0)
            rc = self._get_info(
                item.hDevice, self.RIDI_DEVICENAME, None, ctypes.byref(chars)
            )
            if rc == invalid or chars.value == 0:
                continue

            buf = ctypes.create_unicode_buffer(chars.value + 1)
            rc = self._get_info(
                item.hDevice, self.RIDI_DEVICENAME, buf, ctypes.byref(chars)
            )
            if rc == invalid:
                continue

            name = buf.value.upper()
            # Les chemins HID physiques USB contiennent typiquement VID_xxxx
            # et PID_xxxx. Cela évite de rescanner pour les entrées RDP.
            if "VID_" in name and "PID_" in name:
                names.add(name)

        return frozenset(names)

    def poll(self):
        current = self.snapshot()
        if current is None:
            return False, (0, 0)

        if self.last_snapshot is None:
            self.last_snapshot = current
            return False, (0, 0)

        previous = self.last_snapshot
        self.last_snapshot = current
        if current == previous:
            return False, (0, 0)

        return True, (len(current - previous), len(previous - current))


class OpenRGBBridge:
    def __init__(self, config=None):
        self.config = CONFIG if config is None else config
        self.client = None
        self.pf_device = None
        self.pf_zone = None
        self.motherboard_zones = []
        self.extra_devices = []
        self.razer_blackout = False
        self.soft_resampling = False
        self.razer_masks = {}

    def request_server_rescan(self):
        client = SDKClient(self.config['openrgb_host'], self.config['openrgb_port'],
                           'RGBMerge recovery', protocol=5, io_guard=getattr(self, 'io_guard', None))
        try:
            if client._protocol_version < 5:
                return client._protocol_version
            client.send_packet(140)
            return client._protocol_version
        finally:
            client.disconnect()

    @property
    def bound(self):
        return self.client is not None and bool(self.pf_device or self.extra_devices)

    def clear_bindings(self):
        self.pf_device = self.pf_zone = None
        self.motherboard_zones = []
        self.extra_devices = []
        self.razer_masks = {}

    def invalidate_razer(self):
        self.extra_devices = [d for d in self.extra_devices if not is_razer(d)]

    def inventory(self):
        if self.client is None:
            self.client = SDKClient(self.config['openrgb_host'], self.config['openrgb_port'],
                                    io_guard=getattr(self, 'io_guard', None))
            self.client.stop_event = getattr(self, 'stop_event', None)
        return self.client.snapshot()

    def disconnect(self):
        try:
            if self.client:
                self.client.disconnect()
        except Exception:
            pass
        self.client = None
        self.clear_bindings()

    def blackout(self, deadline):
        if not self.bound:
            return
        # Raw black bypasses ARCTIC's blue floor and the normal mapping gains.
        # No Direct command (which reads inventory), no reconnect, no retries.
        client = self.client
        timeout = client.timeout
        try:
            devices = ([self.pf_device] if self.pf_device else []) + self.extra_devices
            for device in devices:
                remaining = deadline-time.perf_counter()
                if remaining <= 0:
                    break
                client.timeout = min(.1, remaining)
                device.set_colors([RGBColor(0, 0, 0) for _ in device.leds], fast=True)
        finally:
            client.timeout = timeout

    @staticmethod
    def active_mode_name(device):
        try:
            idx = device.active_mode
            if idx is not None and 0 <= idx < len(device.modes):
                return device.modes[idx].name
        except Exception:
            pass
        return ""

    @staticmethod
    def force_direct(device):
        """Réémet réellement le mode Direct au matériel.

        Important sur les contrôleurs ASUS Aura : après une sortie de veille,
        OpenRGB peut encore annoncer ``active_mode == Direct`` alors que le
        contrôleur physique est reparti sur son effet Rainbow autonome. Il ne
        faut donc PAS se fier au mode mis en cache : on renvoie explicitement
        la commande Direct.
        """
        try:
            device.set_mode("direct")
        except ValueError:
            device.set_custom_mode()

    @staticmethod
    def ensure_direct(device):
        # À la connexion aussi, forcer réellement le mode au lieu de se fier
        # à active_mode (qui peut être obsolète après veille/reprise).
        OpenRGBBridge.force_direct(device)

    def rearm_asus_direct(self):
        if not self.client or not self.pf_device:
            raise RuntimeError("Contrôleur ASUS non connecté")
        self.force_direct(self.pf_device)

    def connect(self):
        self.disconnect()
        self.bind(self.inventory())

    def bind(self, devices, direct=True):
        self.clear_bindings()
        self.client.devices = list(devices)
        config = self.config
        zone_needle = str(config["pf360_zone_contains"]).casefold()
        pf_target_count = int(config["pf360_leds"])

        exact = []
        fallback = []
        for dev in self.client.devices:
            board_needle = str(config.get("pf360_device_contains", "")).casefold()
            if not zone_needle or (board_needle and board_needle not in dev.name.casefold()):
                continue
            for zone in dev.zones:
                zname = zone.name.lower()
                count = len(zone.leds)
                if zone_needle and zone_needle in zname and count > 0:
                    exact.append((dev, zone))
                if "addressable" in zname and count > 0:
                    fallback.append((dev, zone))

        pair = None
        for dev, zone in exact:
            if len(zone.leds) == pf_target_count:
                pair = (dev, zone)
                break
        if pair is None and exact:
            pair = exact[0]

        if pair is None:
            for dev, zone in fallback if board_needle else ():
                if len(zone.leds) == pf_target_count:
                    pair = (dev, zone)
                    break
        if pair is None and fallback and board_needle:
            pair = fallback[0]

        if pair is not None:
            self.pf_device, self.pf_zone = pair
            if direct:
                self.ensure_direct(self.pf_device)
            self.motherboard_zones = [zone for zone in self.pf_device.zones
                                      if zone is not self.pf_zone and len(zone.leds) > 0]

        # Périphériques supplémentaires : RAM, clavier, souris.
        needles = [
            str(x).lower()
            for x in config.get("extra_device_contains", [])
            if str(x).strip()
        ]
        self.extra_devices = []

        for dev in self.client.devices:
            if dev is self.pf_device:
                continue
            lname = dev.name.lower()
            explicit = any(n != "*" and n in lname for n in needles)
            automatic = "*" in needles and any(
                mode.name.casefold() == "direct" for mode in getattr(dev, "modes", ()))
            if (explicit or automatic) and dev.leds:
                if direct:
                    if getattr(self, "stop_event", None) is not None and self.stop_event.is_set():
                        raise InterruptedError("Arrêt OpenRGB")
                    self.ensure_direct(dev)
                # Ne pas dédupliquer par nom : deux barrettes RAM identiques
                # apparaissent légitimement avec le même nom dans OpenRGB.
                self.extra_devices.append(dev)
                if is_razer(dev):
                    indices, missing = resolve_mask(dev, config.get("razer_blue_failed_keys", {"keys": []}))
                    self.razer_masks[dev.id] = indices
                    if missing and direct:
                        log(f"Masque Razer : touches non résolues {missing}; vérifier razer_blue_failed_keys")

        if direct:
            log('OpenRGB références reconstruites : ' + ', '.join(
                f'{d.name} ({len(d.leds)} LED)' for d in self.client.devices))

    def push(self, frame):
        if not self.client:
            raise RuntimeError("OpenRGB non connecté")

        config = self.config
        project = resample_christmas if self.soft_resampling else resample
        if self.pf_zone is not None:
            pf_count = len(self.pf_zone.leds)
            p_frame = project(frame, pf_count)

            if config.get("match_fastled_correction_on_pf360", True):
                p_frame = fastled_typical_correction(p_frame)

            # Carte mère ASUS : une seule mise à jour pour TOUT le contrôleur.
            # Sur certains contrôleurs Aura, envoyer Aura Addressable 1 puis
            # Aura Mainboard dans deux paquets de zone successifs peut laisser
            # Aura Mainboard éteint. On compose donc l'image complète du
            # périphérique et on l'envoie atomiquement avec set_colors().
            asus_colors = [RGBColor(0, 0, 0) for _ in self.pf_device.leds]

            # PF360 : conserve la correction FastLED spécifique.
            for led, (r, g, b) in zip(self.pf_zone.leds, p_frame):
                if 0 <= led.id < len(asus_colors):
                    asus_colors[led.id] = RGBColor(r, g, b)

            # Aura Mainboard : reprendre EXACTEMENT le motif du PF360, mais
            # ré-échantillonné de 8 LED vers le nombre de LED de la zone ASUS.
            # Le diagnostic OpenRGB a montré que des couleurs solides identiques
            # sont rendues correctement par les deux zones : aucun remappage RGB
            # ni calibration n'est nécessaire. L'ancien code faisait une moyenne
            # des 8 LED du PF360 et l'envoyait uniformément à la carte mère, ce qui
            # garantissait une différence visuelle dès que l'effet était multicolore.
            for zone in self.motherboard_zones:
                m_frame = resample(p_frame, len(zone.leds))
                if self.razer_blackout:
                    profile = config.get("arctic_device_intensity", {}).get("mainboard", {"gain": 2.1, "blue_floor": 110})
                    m_frame = enhance_arctic(m_frame, **profile)
                for led, (r, g, b) in zip(zone.leds, m_frame):
                    if 0 <= led.id < len(asus_colors):
                        asus_colors[led.id] = RGBColor(r, g, b)

            self.pf_device.set_colors(asus_colors, fast=True)

        for dev in self.extra_devices:
            d_frame = project(frame, len(dev.leds))
            if self.razer_blackout:
                kind = "keyboard" if is_razer(dev) else "mouse" if "m65" in dev.name.casefold() else "other"
                default = {"gain": 2.1, "blue_floor": 110} if kind != "other" else {"gain": 1.0}
                profile = config.get("arctic_device_intensity", {}).get(kind, default)
                d_frame = enhance_arctic(d_frame, **profile)
            if is_razer(dev):
                d_frame = apply_mask(d_frame, self.razer_masks.get(dev.id, ()), self.razer_blackout)
            dev.set_colors(
                [RGBColor(r, g, b) for r, g, b in d_frame],
                fast=True
            )


class RGBMergeApp:
    def __init__(self, start_in_tray=False):
        self.start_in_tray = bool(start_in_tray)
        self.root = tk.Tk()
        self.root.title("RGBMerge")
        self.root.resizable(False, False)

        state = load_json(STATE_PATH, {"mode": int(CONFIG["default_mode"])})
        self.mode = int(state.get("mode", CONFIG["default_mode"]))
        if self.mode not in MODE_NAMES:
            self.mode = int(CONFIG["default_mode"])

        self.engine = EffectsEngine(int(CONFIG["arduino_leds"]))
        self.engine.set_mode(self.mode)
        self.arduino = DirectArduinoBridge()
        self.bridge = OpenRGBBridge()
        self.hid_watcher = PhysicalHIDWatcher()
        self.arduino_error = ""
        self.openrgb_error = ""

        self.runtime = Runtime(self.engine, self.arduino, self.bridge, self.hid_watcher, CONFIG, log)
        self.stop_event = self.runtime.stop
        self.status_lock = threading.Lock()
        self.status_text = "Démarrage…"

        self.tray_icon = None
        self.tray_thread = None
        self.tray_actions = SimpleQueue()

        self.mode_var = tk.StringVar(value=MODE_NAMES[self.mode])
        self.status_var = tk.StringVar(value=self.status_text)

        self.build_ui()

        self.runtime.start()

        self.root.after(200, self.refresh_status)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        self.start_tray()

        # Au démarrage Windows, --tray évite d'afficher la fenêtre :
        # RGBMerge démarre directement dans la zone de notification.
        if self.start_in_tray:
            self.root.iconify()
            self.root.after(100, self.finish_tray_start, 20)

    def finish_tray_start(self, attempts):
        if self.stop_event.is_set() or self.tray_icon is None or not self.start_in_tray:
            return
        if self.tray_icon.visible:
            self.root.withdraw()
        elif attempts and self.tray_thread.is_alive():
            self.root.after(100, self.finish_tray_start, attempts - 1)

    def build_ui(self):
        main = ttk.Frame(self.root, padding=12)
        main.grid(row=0, column=0, sticky="nsew")

        ttk.Label(main, text="RGBMerge", font=("Segoe UI", 13, "bold")).grid(
            row=0, column=0, columnspan=5, pady=(0, 8)
        )

        buttons = [
            (0, "Feu"),
            (1, "Nature"),
            (2, "Server Rack"),
            (3, "Cyberpunk"),
            (4, "Matrix"),
            (5, "Arctic"),
            (6, "Thermique CPU"),
            (CHRISTMAS_MODE, "Noël"),
        ]

        for col, (mode, label) in enumerate(buttons):
            ttk.Button(
                main,
                text=label,
                command=lambda m=mode: self.change_mode(m),
                width=13
            ).grid(row=1 + col // 5, column=col % 5, padx=3, pady=3)

        ttk.Separator(main, orient="horizontal").grid(
            row=3, column=0, columnspan=5, sticky="ew", pady=9
        )

        ttk.Label(main, text="Mode :").grid(row=4, column=0, sticky="w")
        ttk.Label(main, textvariable=self.mode_var).grid(
            row=4, column=1, columnspan=4, sticky="w"
        )

        ttk.Label(main, text="État :").grid(row=5, column=0, sticky="nw", pady=(5, 0))
        ttk.Label(
            main,
            textvariable=self.status_var,
            wraplength=540
        ).grid(row=5, column=1, columnspan=4, sticky="w", pady=(5, 0))

        ttk.Button(main, text="Reconnecter", command=self.force_reconnect).grid(
            row=6, column=0, columnspan=5, pady=(10, 0)
        )

        ttk.Label(
            main,
            text="Le bandeau repasse automatiquement sur son mode Arduino si RGBMerge s'arrête."
        ).grid(row=7, column=0, columnspan=5, pady=(10, 0))

    def set_status(self, text):
        with self.status_lock:
            self.status_text = text

    def refresh_status(self):
        while True:
            try:
                action = self.tray_actions.get_nowait()
            except Empty:
                break
            if action == "quit":
                self.close()
                return
            if action == "show":
                self.start_in_tray = False
                self.show_window()
        m = self.runtime.snapshot()
        cpu = self.runtime.thermal.render_snapshot()
        sensor_status = {'valid': 'actif', 'held': 'dernière valeur conservée', 'fallback': 'repli Arctic'}[cpu.status]
        cpu_label = f"CPU {cpu.temperature:.1f} °C" if cpu.status != 'fallback' else 'CPU indisponible'
        active_effect = ('FEU' if cpu.fire_active else 'ARCTIC') if self.mode == 6 else MODE_NAMES[self.mode]
        text = (f"Arduino : {self.runtime.arduino.status} | OpenRGB : {self.runtime.openrgb.status}\n"
                f"FPS mesurés : simulation {m['simulation']['fps']:.1f}, Arduino {m['arduino']['fps']:.1f}, "
                f"OpenRGB {m['openrgb']['fps']:.1f}\n"
                f"{cpu_label} ({sensor_status}) — {active_effect}")
        self.status_var.set(text)
        if not self.stop_event.is_set():
            self.root.after(200, self.refresh_status)

    def change_mode(self, mode):
        self.mode = int(mode)
        self.runtime.mode = self.mode
        self.mode_var.set(MODE_NAMES[self.mode])
        save_json(STATE_PATH, {"mode": self.mode})
        # Un changement de mode sert aussi de garde-fou après une veille :
        # si Aura est physiquement reparti en Rainbow alors qu'OpenRGB croit
        # encore être en Direct, le thread de rendu réémettra la commande.
        self.runtime.openrgb.rearm.set()
        log(f"Mode -> {MODE_NAMES[self.mode]}")

    def force_reconnect(self):
        self.runtime.reconnect()
        self.set_status("Reconnexion Arduino + récupération OpenRGB demandées…")

    def make_tray_image(self):
        if Image is None or ImageDraw is None:
            return None

        size = 64
        img = Image.new("RGBA", (size, size), (20, 20, 24, 255))
        draw = ImageDraw.Draw(img)

        # Icône simple RGBMerge : anneau RGB + centre sombre.
        draw.ellipse((6, 6, 58, 58), fill=(35, 35, 42, 255), outline=(180, 180, 200, 255), width=2)
        draw.arc((10, 10, 54, 54), start=200, end=320, fill=(255, 0, 150, 255), width=6)
        draw.arc((10, 10, 54, 54), start=320, end=80, fill=(0, 200, 255, 255), width=6)
        draw.arc((10, 10, 54, 54), start=80, end=200, fill=(160, 0, 255, 255), width=6)
        draw.text((21, 20), "N", fill=(255, 255, 255, 255))

        return img

    def start_tray(self):
        if pystray is None:
            log("pystray/Pillow absents : réduction classique Windows uniquement.")
            return

        image = self.make_tray_image()
        menu = pystray.Menu(
            pystray.MenuItem("Ouvrir RGBMerge", self.tray_show, default=True),
            pystray.MenuItem("Quitter RGBMerge", self.tray_quit)
        )
        self.tray_icon = pystray.Icon("RGBMerge", image, "RGBMerge", menu)

        self.tray_thread = threading.Thread(
            target=self.run_tray,
            daemon=True
        )
        self.tray_thread.start()

    def run_tray(self):
        try:
            self.tray_icon.run()
        except OSError as exc:
            log(f"Zone de notification indisponible : {exc}")

    def tray_show(self, icon=None, item=None):
        self.tray_actions.put("show")

    def tray_quit(self, icon=None, item=None):
        self.tray_actions.put("quit")

    def hide_to_tray(self):
        # Le bouton X ne quitte plus : il masque l'interface et laisse
        # RGBMerge tourner dans la zone de notification.
        if self.tray_icon is not None and self.tray_icon.visible:
            self.root.withdraw()
        else:
            self.close()

    def show_window(self):
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        try:
            self.root.focus_force()
        except Exception:
            pass

    def close(self):
        self.stop_event.set()
        save_json(STATE_PATH, {"mode": self.mode})

        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass

        def finish_close():
            if any(t.is_alive() for t in self.runtime.threads):
                self.root.after(100, finish_close)
            else:
                self.root.destroy()
        finish_close()

    def run(self):
        self.root.mainloop()


def parse_args():
    parser = argparse.ArgumentParser(description="RGBMerge")
    parser.add_argument(
        "--tray",
        action="store_true",
        help="Démarre directement masqué dans la zone de notification.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    if os.name == 'nt':
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        name = 'Local\\NoxxRGB_' + hashlib.sha256(str(LEGACY_DIR).casefold().encode()).hexdigest()[:16]
        mutex = kernel32.CreateMutexW(None, False, name)
        if ctypes.get_last_error() == 183:
            kernel32.CloseHandle(mutex)
            raise SystemExit('RGBMerge est déjà lancé pour ce projet.')
        if not mutex:
            raise ctypes.WinError(ctypes.get_last_error())
        atexit.register(kernel32.CloseHandle, mutex)
    migrate_profile(DATA_DIR, LEGACY_DIR)
    CONFIG.update(read_config())
    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False
    LOGGER.addHandler(RotatingFileHandler(
        LOG_PATH, maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8"))
    if not CONFIG_PATH.exists():
        save_json(CONFIG_PATH, CONFIG)
    RGBMergeApp(start_in_tray=args.tray).run()
