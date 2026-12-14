import json
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from RGBMerge import DEFAULT_CONFIG, RGBMergeApp, OpenRGBBridge, load_json, resample
from noxx_openrgb import RazerRecovery, SDKClient
from noxx_runtime import LatestFrame, OpenRGBWorker, OutputWorker
from noxx_serial import SerialOutput
from noxx_thermal import select_cpu_sensor


class ReleaseRegressionTests(unittest.TestCase):
    def test_adalight_header_uses_count_minus_one(self):
        for count in (1, 60, 150, 256, 65536):
            with self.subTest(count=count):
                link = SerialOutput({"arduino_leds": count}, resample, lambda _: None)
                high, low, checksum = link.header[3:]
                self.assertEqual(link.header[:3], b"Ada")
                self.assertEqual((high << 8) | low, count - 1)
                self.assertEqual(checksum, high ^ low ^ 0x55)
        legacy = SerialOutput({"arduino_leds": 150, "adalight_exact_count": True}, resample, lambda _: None)
        self.assertEqual(struct.unpack(">H", legacy.header[3:5])[0], 150)

    def test_invalid_settings_are_isolated(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "config.json"
            config.write_text(json.dumps({"default_mode": "invalid", "arduino_leds": 99}), encoding="utf-8-sig")
            self.assertEqual(load_json(config, DEFAULT_CONFIG)["default_mode"], DEFAULT_CONFIG["default_mode"])
            self.assertEqual(load_json(config, DEFAULT_CONFIG)["arduino_leds"], 99)
            config.write_text("[]", encoding="utf-8")
            self.assertEqual(load_json(config, DEFAULT_CONFIG), DEFAULT_CONFIG)

    def test_controller_selection_defaults_to_direct_and_handles_identical_models(self):
        def fixture(index, mode):
            return NS(id=index, name="Unknown light", leds=[NS(id=0)],
                      modes=[NS(name=mode)], zones=[])
        bridge = OpenRGBBridge(DEFAULT_CONFIG)
        bridge.client = NS()
        devices = [fixture(0, "Direct"), fixture(1, "DIRECT"), fixture(2, "Static")]
        with patch.object(bridge, "ensure_direct") as direct:
            bridge.bind(devices)
        self.assertEqual(bridge.extra_devices, devices[:2])
        self.assertEqual(direct.call_count, 2)
        self.assertIsNone(bridge.pf_device)

    def test_old_sdk_reconnect_can_continue_with_inventory(self):
        bridge = OpenRGBBridge(DEFAULT_CONFIG)
        sdk = NS(_protocol_version=4)
        with patch("RGBMerge.SDKClient", return_value=sdk):
            sdk.send_packet = lambda _: self.fail("SDK v4 rescan")
            sdk.disconnect = lambda: None
            self.assertEqual(bridge.request_server_rescan(), 4)
        recovery = RazerRecovery({})
        recovery.begin_resume(0, 3)
        self.assertEqual(recovery.action(3), "rescan")
        recovery.rescanned(3)
        self.assertFalse(recovery.inventory([], 7))
        self.assertTrue(recovery.inventory([], 9))

    def test_mode_recovery_without_asus_keeps_other_devices_connected(self):
        stop = threading.Event()
        writes = []
        bridge = NS(bound=True, pf_device=None, client=None)
        def push(frame):
            writes.append(frame)
            stop.set()
            return 1
        bridge.push = push
        bridge.disconnect = lambda: None
        latest = LatestFrame()
        latest.publish(1, 0, [(20, 30, 40)])
        worker = OpenRGBWorker(bridge, latest, stop, 30, lambda _: None, None, DEFAULT_CONFIG)
        worker.inventory_at = float("inf")
        worker.rearm.set()
        worker.run()
        self.assertEqual(writes, [((20, 30, 40),)])
        self.assertFalse(worker.rearm.is_set())

    def test_openrgb_socket_is_closed_if_setup_fails(self):
        with patch("noxx_openrgb.socket.create_connection") as connect:
            sock = connect.return_value
            sock.setsockopt.side_effect = OSError("socket option")
            with self.assertRaises(OSError):
                SDKClient("localhost", 6742)
            sock.close.assert_called_once()

    def test_close_error_does_not_abort_retry(self):
        def close():
            raise OSError("device already gone")
        worker = OutputWorker(NS(disconnect=close), LatestFrame(), threading.Event(), 30, lambda _: None)
        worker.failed(ConnectionError("link lost"))
        worker.failed(ConnectionError("link lost"))
        self.assertEqual(worker.failures, 2)
        self.assertEqual(worker.metrics.snapshot()["errors"], 2)

    def test_window_can_quit_without_working_tray(self):
        app = RGBMergeApp.__new__(RGBMergeApp)
        app.tray_icon = NS(visible=False)
        app.close = lambda: self.assertFalse(app.tray_icon.visible)
        with patch.object(app, "close", wraps=app.close) as close:
            app.hide_to_tray()
        close.assert_called_once()

    def test_malformed_sensor_entries_are_ignored(self):
        self.assertIsNone(select_cpu_sensor([None, {"name": "CPU Package", "value": True,
                                                   "hardware_type": "Cpu", "sensor_type": "Temperature"}]))
