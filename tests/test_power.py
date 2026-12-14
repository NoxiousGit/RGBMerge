"""Power transitions with virtual time; no sleep, serial port or RGB hardware."""
from pathlib import Path
import os
import sys
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from NoxxRGB_Sync import OpenRGBBridge
from noxx_power import (PowerState, WindowsPowerMonitor, EffectClock, PBT_APMSUSPEND,
                        PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND)
from noxx_runtime import LatestFrame, OpenRGBWorker, OutputWorker
from noxx_openrgb import RazerRecovery, SDKClient
from noxx_thermal import ThermalController, TemperatureReading
from test_noxx import device, HID, MockBridge


class VirtualStop:
    def __init__(self, clock, end, events=()):
        self.clock, self.end, self.events = clock, end, list(events)
    def is_set(self):
        return self.clock[0] >= self.end
    def wait(self, seconds):
        self.clock[0] += max(.001, seconds)
        while self.events and self.events[0][0] <= self.clock[0]:
            _, action = self.events.pop(0)
            action()
        return self.is_set()


class RGBBridge:
    def __init__(self, clock, inventory):
        self.clock, self.devices = clock, inventory
        self.client = NS(devices=inventory, poll_changed=lambda:False)
        self.bound = True
        self.writes, self.scans, self.binds, self.blacks = [], [], [], []
        self.io_guard = lambda:True
    def disconnect(self):
        self.bound = False
        self.client = None
    def blackout(self, deadline):
        assert self.io_guard()
        self.blacks.append(self.clock[0])
    def invalidate_razer(self): pass
    def request_server_rescan(self):
        assert self.io_guard()
        self.scans.append(self.clock[0])
    def inventory(self):
        self.client = NS(devices=self.devices, poll_changed=lambda:False)
        return self.devices
    def bind(self, devices, direct=True):
        assert self.io_guard()
        self.client = NS(devices=devices, poll_changed=lambda:False)
        self.bound = True
        if direct:
            self.binds.append((self.clock[0], tuple(d.id for d in devices)))
    def push(self, frame):
        assert self.io_guard()
        self.writes.append((self.clock[0], tuple(frame), self.razer_blackout))
        return 1


class PowerTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'Windows ctypes callback')
    def test_native_registration_and_unregistration_lifetime(self):
        monitor = WindowsPowerMonitor(PowerState(), threading.Event(), lambda _:None)
        registrations, unregistrations = [], []
        def register(flags, recipient, handle):
            registrations.append(flags)
            handle._obj.value = 123
            return 0
        def unregister(handle):
            unregistrations.append(handle.value)
            return 0
        dll = NS(PowerRegisterSuspendResumeNotification=register,
                 PowerUnregisterSuspendResumeNotification=unregister)
        with patch('noxx_power.ctypes.WinDLL', return_value=dll):
            monitor.register()
            self.assertTrue(monitor.available)
            self.assertEqual(monitor.parameters.Callback(None, PBT_APMSUSPEND, None), 0)
            self.assertTrue(monitor.power.snapshot().suspended)
            monitor.close(); monitor.close()
        self.assertEqual(registrations, [2]); self.assertEqual(unregistrations, [123])

    def test_suspend_resume_pair_deduplicated_and_repeated_cycles(self):
        power = PowerState()
        for start in [0, 100]:
            self.assertTrue(power.notify(PBT_APMSUSPEND, start))
            self.assertFalse(power.notify(PBT_APMSUSPEND, start+.1))
            self.assertTrue(power.notify(PBT_APMRESUMEAUTOMATIC, start+10))
            generation = power.snapshot().generation
            self.assertFalse(power.notify(PBT_APMRESUMESUSPEND, start+40))
            self.assertFalse(power.notify(PBT_APMRESUMEAUTOMATIC, start+41))
            self.assertEqual(power.snapshot().generation, generation)
            self.assertEqual(power.snapshot().ready_at, start+13)
        self.assertEqual(power.drain_messages(), ['Veille détectée', 'Réveil détecté']*2)

    def test_resume_without_suspend_and_native_callback_no_io(self):
        power = PowerState(); stop = threading.Event()
        monitor = WindowsPowerMonitor(power, stop, lambda _:self.fail('log in callback'))
        self.assertEqual(monitor._notify(None, PBT_APMRESUMEAUTOMATIC, None), 0)
        self.assertEqual(power.snapshot().generation, 1)
        self.assertFalse(power.notify(999))
        stop.set()
        monitor._notify(None, PBT_APMSUSPEND, None)
        self.assertFalse(power.snapshot().suspended)

    def test_active_clock_preserves_phase_across_long_sleep(self):
        power = PowerState(); clock = EffectClock(0)
        self.assertEqual(clock.step(.1, power.snapshot()), (.1, .1))
        power.notify(PBT_APMSUSPEND, .2)
        self.assertEqual(clock.step(.2, power.snapshot()), (.1, 0))
        power.notify(PBT_APMRESUMEAUTOMATIC, 3600)
        self.assertEqual(clock.step(3600, power.snapshot()), (.1, 0))
        elapsed, dt = clock.step(3600.1, power.snapshot())
        self.assertAlmostEqual(elapsed, .2); self.assertAlmostEqual(dt, .1)

    def test_wake_preserves_thermal_and_restarts_hold_budget(self):
        thermal = ThermalController()
        thermal.update(TemperatureReading(72, 'CPU Package', 'cpu'), 0)
        thermal.resume(3600)
        state = thermal.update(None, 3601)
        self.assertEqual((state.temperature, state.fire_active, state.status), (72, True, 'held'))
        state = thermal.update(TemperatureReading(60, 'CPU Package', 'cpu'), 3602)
        self.assertGreater(state.temperature, 60); self.assertLess(state.temperature, 72)

    def test_no_stale_blackout_if_worker_misses_suspend(self):
        power = PowerState(); bridge = MockBridge(); bridge.blackout = lambda _:self.fail('late black')
        worker = OutputWorker(bridge, LatestFrame(), threading.Event(), 60, lambda _:None, power)
        power.notify(PBT_APMSUSPEND, 1); power.notify(PBT_APMRESUMEAUTOMATIC, 100)
        self.assertTrue(worker.power_gate(100))
        self.assertFalse(bridge.connected)
        self.assertEqual(worker.retry_at, 103)

    def test_close_error_does_not_lose_resume_request(self):
        power = PowerState(); bridge = MockBridge()
        def disconnect():raise OSError('port removed during sleep')
        bridge.disconnect = disconnect
        worker = OutputWorker(bridge, LatestFrame(), threading.Event(), 60, lambda _:None, power)
        power.notify(PBT_APMRESUMEAUTOMATIC, 100)
        self.assertTrue(worker.power_gate(100))
        self.assertTrue(worker.resume_pending); self.assertEqual(worker.retry_at, 103)

    def test_black_frame_bypasses_arctic_blue_floor(self):
        writes = []
        d = NS(leds=[None]*4, set_colors=lambda colors, fast:writes.append(colors))
        bridge = OpenRGBBridge(); bridge.client = NS(timeout=2)
        bridge.pf_device = d; bridge.razer_blackout = True
        with patch('NoxxRGB_Sync.time.perf_counter', return_value=0):
            bridge.blackout(.4)
        self.assertTrue(writes)
        self.assertTrue(all((c.red, c.green, c.blue) == (0,0,0) for c in writes[0]))
        self.assertEqual(bridge.client.timeout, 2)

    def test_sdk_rejects_next_packet_on_power_generation_change(self):
        client = SDKClient.__new__(SDKClient)
        client.io_guard = lambda:False
        with self.assertRaises(InterruptedError):client.send_packet(1050, b'x')
        with self.assertRaises(InterruptedError):client._exact(16, 999)

    def test_resume_recovers_motherboard_even_without_razer(self):
        recovery = RazerRecovery({'openrgb_required_devices':[]})
        recovery.observe_hid(HID, 0)
        recovery.begin_resume(10, 13)
        recovery.observe_hid(set(), 11)
        self.assertIsNone(recovery.action(12.99))
        self.assertEqual(recovery.action(13), 'rescan')
        recovery.rescanned(13)
        recovery.observe_hid(HID, 14)
        self.assertEqual(recovery.attempts, 1)
        self.assertEqual(recovery.state, 'settling')

    def recovery_run(self, missing=False, second_suspend=False):
        clock = [0.0]; power = PowerState()
        latest = LatestFrame(); latest.publish(1, 0, [(4,17,31)]*150, True)
        ram = device('Corsair Vengeance RGB Pro DDR4', 10, 1, 'ram')
        keyboard = device(index=0)
        old = [keyboard, ram]
        bridge = RGBBridge(clock, old)
        fresh = [device('Corsair Vengeance RGB Pro DDR4', 10, 0, 'ram'), device(index=1)]
        def resume():
            power.notify(PBT_APMRESUMEAUTOMATIC, clock[0])
            bridge.devices = [fresh[1]] if missing else fresh
        events = [(.1, lambda:power.notify(PBT_APMSUSPEND, clock[0])),
                  (1, resume), (1.1, lambda:power.notify(PBT_APMRESUMESUSPEND, clock[0])),
                  (5, lambda:latest.publish(99, clock[0], [(230,50,0)]*150, False))]
        if second_suspend:
            events += [(6, lambda:power.notify(PBT_APMSUSPEND, clock[0])), (7, resume)]
        stop = VirtualStop(clock, 150 if missing else 19, events)
        logs = []
        worker = OpenRGBWorker(bridge, latest, stop, 30, logs.append, NS(snapshot=lambda:HID),
                               {'openrgb_required_devices':[]}, power)
        worker.recovery.observe_hid(HID, 0)
        from collections import Counter
        from noxx_openrgb import identity
        worker.recovery.expected = Counter([identity(ram)])
        with patch('noxx_runtime.time.perf_counter', side_effect=lambda:clock[0]):
            worker.run()
        return bridge, worker, logs

    def test_full_resume_delayed_stable_rebind_and_current_thermal_frame(self):
        bridge, worker, logs = self.recovery_run()
        self.assertEqual(len(bridge.scans), 1)
        self.assertGreaterEqual(bridge.scans[0], 4)
        self.assertEqual(len(bridge.blacks), 1)
        self.assertGreaterEqual(bridge.binds[0][0], bridge.scans[0]+4.5)
        self.assertEqual(bridge.binds[0][1], (0,1))
        after = [w for w in bridge.writes if w[0] >= 1]
        self.assertTrue(after)
        self.assertEqual(after[0][1][0], (230,50,0))
        self.assertFalse(after[0][2])
        self.assertFalse(any(.1 <= t < bridge.binds[0][0] for t,_,_ in bridge.writes))
        self.assertIn('OpenRGB : rescan après réveil', logs)
        self.assertIn('Contrôleurs rebindés', logs)
        self.assertTrue(any('Frame courante restaurée' in line for line in logs))

    def test_incomplete_inventory_cannot_bypass_backoff_or_report_restored(self):
        bridge, worker, logs = self.recovery_run(missing=True)
        self.assertEqual(len(bridge.scans), 5)
        self.assertEqual(worker.recovery.state, 'exhausted')
        self.assertTrue(bridge.binds)
        self.assertGreater(bridge.binds[0][0], bridge.scans[-1]+15)
        self.assertFalse(any('Frame courante restaurée' in line for line in logs))
        self.assertTrue(any('Reprise OpenRGB incomplète' in line for line in logs))

    def test_second_sleep_cancels_first_recovery(self):
        bridge, worker, logs = self.recovery_run(second_suspend=True)
        self.assertEqual(len(bridge.scans), 2)
        self.assertGreaterEqual(bridge.scans[1], 10)
        self.assertGreaterEqual(bridge.binds[0][0], bridge.scans[1]+4.5)

    def test_inventory_crossing_resume_is_discarded(self):
        power = PowerState(); latest = LatestFrame()
        bridge = NS(bind=lambda _:self.fail('stale inventory bound'))
        def inventory():
            power.notify(PBT_APMRESUMEAUTOMATIC)
            return [device()]
        bridge.inventory = inventory
        worker = OpenRGBWorker(bridge, latest, threading.Event(), 30, lambda _:None, None, {}, power)
        with self.assertRaises(InterruptedError):worker._inventory(0, False)

    def test_arduino_reconnect_waits_and_resends_latest_without_reset(self):
        clock = [0.0]; power = PowerState(); latest = LatestFrame()
        latest.publish(1, 0, [(10,20,30)], True)
        bridge = MockBridge(); black = []
        bridge.blackout = lambda deadline:black.append(clock[0])
        connections = []
        original = bridge.connect
        def connect():connections.append(clock[0]); original()
        bridge.connect = connect
        stop = VirtualStop(clock, 6, [(.1, lambda:power.notify(PBT_APMSUSPEND, clock[0])),
            (1, lambda:power.notify(PBT_APMRESUMEAUTOMATIC, clock[0])),
            (2, lambda:latest.publish(2, 2, [(200,60,0)], False))])
        worker = OutputWorker(bridge, latest, stop, 60, lambda _:None, power)
        with patch('noxx_runtime.time.perf_counter', side_effect=lambda:clock[0]):worker.run()
        self.assertEqual(len(connections), 2); self.assertGreaterEqual(connections[-1], 4)
        self.assertEqual(len(black), 1)
        self.assertEqual(bridge.frames[-1], ((200,60,0),))
        self.assertFalse(bridge.razer_blackout)


if __name__ == '__main__':unittest.main(verbosity=2)
