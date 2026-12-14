from pathlib import Path
from math import sin, tau
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from NoxxRGB_Sync import CHRISTMAS_PALETTE, EffectsEngine

SKETCH = ROOT


def numbers(name):
    tables = (SKETCH / "ChristmasTables.h").read_text()
    body = tables.split(name, 1)[1].split("= {", 1)[1].split("};", 1)[0]
    return [int(n, 0) for n in re.findall(r"0x[\da-fA-F]+|\d+", body)]


def pairs(values, count):
    return list(zip(*(iter(values),) * count, strict=True))


class ChristmasFirmwareTest(unittest.TestCase):
    def test_tables_and_render(self):
        engine = EffectsEngine(150)
        colors = pairs(numbers("christmasColors"), 2)
        positions = numbers("christmasPositions")
        envelope = numbers("christmasEnvelope")
        bulbs = pairs(numbers("christmasBulbs"), 5)
        self.assertEqual(colors, [color[:2] for color in CHRISTMAS_PALETTE])
        self.assertEqual(positions, [round(position * 256) & 65535 for position in engine.christmas_positions])
        self.assertEqual(envelope, [round((0.5 + 0.5 * sin(tau*i/256))**12 * 32768) for i in range(256)])
        self.assertEqual(bulbs, [(center, round(offset*(1<<32)/tau) & 0xffffffff, *color)
                                 for center, offset, color in engine.christmas_bulbs])
        self.assertTrue(all(0 < center < 149 for center, *_ in bulbs))
        absolute_sum = 0
        max_error = 0
        sample_count = 1800
        native = ROOT / "build" / "native-frames.rgb"
        native_frames = native.read_bytes() if native.exists() else None
        if native_frames is not None:
            self.assertEqual(len(native_frames), sample_count * 450)
        for frame_index in range(sample_count):
            ticks = round(frame_index * 250000 / 30)
            reference = engine.christmas(ticks / 250000)
            phase = ((ticks * 1275) >> 16) & 65535
            frame = [(*colors[((position + phase) >> 8) & 255], 0) for position in positions]
            for center, offset, r, g, b in bulbs:
                sparkle = (ticks * 3555 + offset) & 0xffffffff
                sample, fraction = sparkle >> 24, (sparkle >> 16) & 255
                strength = (envelope[sample] * (256-fraction) + envelope[(sample+1)&255] * fraction + 128) >> 8
                if strength < 492:
                    continue
                for index in range(center-1, center+2):
                    blend = (strength * (174 if index == center else 49) + 128) >> 8
                    frame[index] = tuple(((src << 15) + (dest-src)*blend) >> 15
                                         for src, dest in zip(frame[index], (r,g,b)))
            if native_frames is not None:
                start = frame_index * 450
                self.assertEqual(bytes(v for pixel in frame for v in pixel), native_frames[start:start + 450])
            for observed, expected in zip(frame, reference):
                for got, want in zip(observed, expected):
                    error = abs(got-want)
                    absolute_sum += error
                    max_error = max(max_error, error)
        mean = absolute_sum / (sample_count * 150 * 3)
        print(f"{sample_count} frames; mean channel deviation {mean:.4f}/255, max {max_error}/255")
        self.assertLess(mean, 0.15)
        self.assertLessEqual(max_error, 30)


if __name__ == "__main__":
    unittest.main()
