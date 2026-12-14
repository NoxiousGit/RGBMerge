import binascii
from collections import Counter
import math
from pathlib import Path
import random
import socket
import struct
import sys
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from NoxxRGB_Sync import (CHRISTMAS_MODE, MODE_NAMES, EffectsEngine, CONFIG, OpenRGBBridge,
                          resample, resample_christmas, fastled_typical_correction, sin16)
from noxx_openrgb import SDKClient, RazerRecovery, TopologyChanged, identity, fingerprint
from noxx_runtime import LatestFrame, OutputWorker, OpenRGBWorker, Runtime
from noxx_serial import SerialOutput
from noxx_thermal import ThermalController, TemperatureReading, select_cpu_sensor
from noxx_keyboard import resolve_mask, apply_mask, mask_is_active, enhance_arctic


def device(name='Razer Blackwidow Chroma Tournament Edition', count=132, index=0, serial='razer', location='usb'):
    return NS(name=name, leds=[None]*count, id=index, type='Keyboard', zones=[],
              metadata=NS(vendor='test', serial=serial, location=location))


HID = frozenset(f'USB#VID_1532&PID_0209&MI_{i:02X}#instance' for i in range(3))


class ThermalTests(unittest.TestCase):
    def test_exact_thresholds(self):
        controller = ThermalController()
        for temp, active, heat, speed in [(42,False,0,1), (44,False,0,1), (45,True,0,1),
                                         (50,True,5/45,1+0.8*5/45), (67.5,True,.5,1.4),
                                         (90,True,1,1.8), (100,True,1,1.8)]:
            with self.subTest(temp=temp):
                state = controller.map_temperature(temp)
                self.assertEqual(state.fire_active, active)
                self.assertAlmostEqual(state.heat, heat)
                self.assertAlmostEqual(state.speed_multiplier, speed)

    def test_hysteresis_no_flicker(self):
        c=ThermalController({'smoothing_seconds':0.1})
        active=[]
        for now,temp in enumerate([42,44,45.1,44,43.5,42.9,44,46]):
            active.append(c.update(TemperatureReading(temp,'cpu','id'),now*10).fire_active)
        self.assertEqual(active,[False,False,True,True,True,False,False,True])

    def test_sensor_priority_rejects_acpi_gpu_zero_nan(self):
        sensors = [dict(hardware_type='Cpu',sensor_type='Temperature',name=name,value=65,identifier=name)
                   for name in ['Core (Tctl/Tdie)','CPU Package','CPU (Tctl/Tdie)']]
        self.assertEqual(select_cpu_sensor(sensors).sensor,'CPU (Tctl/Tdie)')
        self.assertEqual(select_cpu_sensor(sensors[:2]).sensor,'CPU Package')
        for value in [0,float('nan'),float('inf'),-10,500]:
            self.assertIsNone(select_cpu_sensor([dict(sensors[0],value=value)]))
        self.assertIsNone(select_cpu_sensor([dict(sensors[0],hardware_type='GpuNvidia')]))
        self.assertIsNone(select_cpu_sensor([dict(sensors[0],name='ACPI Thermal Zone')]))

    def test_loss_hold_fallback_recovery_ema(self):
        c = ThermalController()
        s = c.update(TemperatureReading(72,'CPU Package','id'),0)
        self.assertEqual(s.temperature,72)
        self.assertEqual(c.update(None,10).status,'held')
        self.assertEqual(c.snapshot().temperature,72)
        self.assertEqual(c.update(None,16).status,'fallback')
        self.assertGreater(c.snapshot().temperature,42)
        s = c.update(TemperatureReading(80,'CPU Package','id'),17)
        self.assertEqual(s.status,'valid')
        self.assertLess(s.temperature,80)
        c.update(TemperatureReading(80,'CPU Package','id'),21)
        self.assertGreater(c.snapshot().temperature,s.temperature)

    def test_ema_time_constant(self):
        c = ThermalController()
        c.update(TemperatureReading(45,'x','x'),0)
        value = c.update(TemperatureReading(65,'x','x'),4).temperature
        self.assertAlmostEqual(value,45+20*(1-math.exp(-1)))

    def test_render_interpolates_sensor_samples(self):
        c=ThermalController()
        c.update(TemperatureReading(45,'x','x'),0)
        target=c.update(TemperatureReading(65,'x','x'),4).temperature
        self.assertEqual(c.render_snapshot(4).temperature,45)
        self.assertAlmostEqual(c.render_snapshot(4.5).temperature,(45+target)/2)
        self.assertAlmostEqual(c.render_snapshot(5).temperature,target)

    def test_thermal_engine_uses_existing_fire(self):
        c = ThermalController()
        engine = EffectsEngine(150); engine.set_mode(6)
        with patch.object(engine,'organic',return_value=[(255,68,0)]*150) as fire:
            frame = engine.frame(3,.02,c.map_temperature(55))
            self.assertEqual(frame,[(255,68,0)]*150)
            fire.assert_called_once()
        with patch.object(engine,'organic') as fire:
            frame = engine.frame(4,.02,c.map_temperature(42))
            fire.assert_not_called()
            self.assertEqual(frame,engine.arctic(4))


class KeyboardMaskTests(unittest.TestCase):
    def test_azerty_names_follow_led_reordering(self):
        names=['Key: W','Key: U','Key: S','Key: Left Windows','Key: Z','Key: A']
        d=NS(leds=[NS(name=n) for n in names])
        indices,missing=resolve_mask(d,{'layout':'azerty_fr'})
        self.assertFalse(missing);self.assertEqual(indices,{0,1,2,3})
        d.leds.reverse()
        indices,missing=resolve_mask(d,{'layout':'azerty_fr'})
        self.assertFalse(missing);self.assertEqual(indices,{2,3,4,5})
    def test_rules_and_frame_preserved(self):
        frame=[(10,20,30)]*6
        for mode,fire_active,active in [(5,True,True),(6,False,True),(6,True,False),
                                      (0,False,False),(1,False,False)]:
            self.assertEqual(mask_is_active(mode,fire_active),active)
            masked=apply_mask(frame,{0,1,2,3},active)
            self.assertEqual(masked[0],(0,0,0) if active else frame[0])
            self.assertEqual(masked[4:],frame[4:])
        self.assertEqual(frame,[(10,20,30)]*6)
    def test_metadata_current_after_rebind(self):
        latest=LatestFrame();latest.publish(20,20,[(1,2,3)],True)
        bridge=MockBridge();worker=OutputWorker(bridge,latest,threading.Event(),60,lambda _:None)
        worker.send_latest(time.perf_counter());self.assertTrue(bridge.razer_blackout)
        latest.publish(21,21,[(255,30,0)],False);worker.send_at=0
        worker.send_latest(time.perf_counter());self.assertFalse(bridge.razer_blackout)


class HotplugTests(unittest.TestCase):
    def recovery(self):
        return RazerRecovery({'openrgb_required_devices':[]})

    def test_hid_bounce_and_full_interfaces(self):
        r = self.recovery(); r.observe_hid(HID,0)
        self.assertTrue(r.observe_hid(set(),1))
        self.assertEqual(r.state,'absent'); self.assertIsNone(r.action(100))
        r.observe_hid({next(iter(HID))},101)
        self.assertIsNone(r.action(110))
        r.observe_hid(HID,111)
        self.assertIsNone(r.action(113.9)); self.assertEqual(r.action(114),'rescan')

    def test_missing_razer_never_counts_as_reconnected(self):
        r = self.recovery(); r.observe_hid(HID,0); r.begin(0)
        r.rescanned(3)
        mouse = device('Corsair M65 PRO',15,0,'mouse')
        self.assertFalse(r.inventory([mouse],6))
        self.assertFalse(r.inventory([mouse],8))
        self.assertNotEqual(r.state,'recovered')
        r.inventory([mouse],19); self.assertEqual(r.state,'backoff')

    def test_partial_list_not_complete_and_identity_reorder(self):
        r = self.recovery()
        ram1 = device('RAM',10,0,'','I2C 5A'); ram2 = device('RAM',10,1,'','I2C 5B')
        keyboard = device(index=2)
        r.expected = Counter([identity(ram1),identity(ram2)])
        r.begin(0); r.rescanned(3)
        self.assertFalse(r.inventory([ram1,keyboard],6))
        self.assertFalse(r.inventory([ram1,keyboard],8))
        ram1.id=2;ram2.id=0;keyboard.id=1
        self.assertFalse(r.inventory([ram2,keyboard,ram1],9))
        self.assertTrue(r.inventory([ram2,keyboard,ram1],10.5))
        self.assertNotEqual(identity(ram1),identity(ram2))

    def test_bounded_retries_then_new_hotplug_rearms(self):
        r = self.recovery(); r.observe_hid(HID,0); r.begin(0)
        now = 3
        for i in range(5):
            r.rescanned(now); now+=20; r.poll_failed(now)
            if i<4:
                self.assertEqual(r.state,'backoff'); now=r.due
        self.assertEqual(r.state,'exhausted')
        self.assertIsNone(r.action(now+10000))
        r.observe_hid(set(),now+1);r.observe_hid(HID,now+2)
        self.assertEqual(r.action(now+5),'rescan')
        self.assertEqual(r.attempts,0)

    def test_manual_reconnect_same_machine(self):
        r=self.recovery();r.observe_hid(HID,0);r.begin(5)
        self.assertIsNone(r.action(7));self.assertEqual(r.action(8),'rescan')

    def test_configured_required_peripherals(self):
        r = RazerRecovery({"openrgb_required_devices": [
            {"contains": "ASUS TUF GAMING B550-PLUS WIFI II", "count": 1, "leds": 12},
            {"contains": "Corsair Vengeance RGB Pro DDR4", "count": 2, "leds": 10},
            {"contains": "Corsair M65 PRO", "count": 1, "leds": 15},
        ]})
        r.begin(0);r.rescanned(3)
        self.assertFalse(r.inventory([device()],6));self.assertFalse(r.inventory([device()],8))


class FakeSerial:
    def __init__(self, partial=17, fail=False):
        self.is_open=True;self.out_waiting=0;self.data=bytearray();self.partial=partial;self.fail=fail
    def write(self,data):
        if self.fail: return 0
        n=min(len(data),self.partial);self.data.extend(data[:n]);return n
    def close(self): self.is_open=False
    def read(self,size): return b'NXA'+binascii.crc_hqx(self.data[6:],0xFFFF).to_bytes(2,'big')


class SerialTests(unittest.TestCase):
    def bridge(self, port):
        b=SerialOutput(CONFIG,resample,lambda _:None);b.serial_port=port;b.ack=True
        return b
    def test_partial_write_and_no_flush(self):
        port=FakeSerial();b=self.bridge(port)
        self.assertEqual(b.push([(4,17,31)]*150),456)
        self.assertEqual(len(port.data),456);self.assertEqual(b.acknowledged,1)

    def test_christmas_sends_all_150_colors_unchanged(self):
        engine = EffectsEngine()
        engine.set_mode(CHRISTMAS_MODE)
        colors = engine.frame(4, 0)
        port = FakeSerial()
        bridge = self.bridge(port)
        self.assertEqual(bridge.push(colors), 456)
        self.assertEqual(bytes(port.data[6:]), bytes(c for rgb in colors for c in rgb))
        self.assertEqual(bridge.acknowledged, 1)
    def test_zero_write_and_crc_error(self):
        b=self.bridge(FakeSerial(fail=True))
        with self.assertRaises(TimeoutError):b.push([(0,0,0)]*150)
        b=self.bridge(FakeSerial());b.serial_port.read=lambda n:b'NXA00'
        with self.assertRaises(RuntimeError):b.push([(0,0,0)]*150)
        self.assertEqual(b.crc_errors,1)
    def test_disconnect_serializes_with_write(self):
        port=FakeSerial(456);b=self.bridge(port)
        entered=threading.Event();release=threading.Event()
        original=port.write
        def write(data):
            entered.set();release.wait(1);self.assertTrue(port.is_open);return original(data)
        port.write=write
        t=threading.Thread(target=b.push,args=([(1,2,3)]*150,));t.start();self.assertTrue(entered.wait(1))
        closer=threading.Thread(target=b.disconnect);closer.start()
        self.assertTrue(port.is_open);release.set();t.join(1);closer.join(1)
        self.assertFalse(port.is_open);self.assertIsNone(b.serial_port)
    def test_driver_queue_never_accumulates(self):
        p=FakeSerial();p.out_waiting=10;b=self.bridge(p)
        self.assertEqual(b.push([(1,2,3)]*150),0);self.assertEqual(len(p.data),0)


class TransportTests(unittest.TestCase):
    def test_fragmented_response_and_notification(self):
        left,right=socket.socketpair()
        c=SDKClient.__new__(SDKClient);c.sock=left;c.timeout=.5;c.changed=False
        def server():
            right.recv(1024)
            reply=struct.pack('<4sIII',b'ORGB',0,100,0)+struct.pack('<4sIII',b'ORGB',0,0,4)+struct.pack('<I',5)
            for byte in reply: right.sendall(bytes([byte]))
            right.close()
        t=threading.Thread(target=server);t.start()
        self.assertEqual(c.request(0),struct.pack('<I',5));self.assertTrue(c.changed)
        t.join();c.disconnect()
    def test_eof_is_bounded(self):
        a,b=socket.socketpair();b.close();c=SDKClient.__new__(SDKClient);c.sock=a;c.timeout=.1
        with self.assertRaises(ConnectionError):c._exact(16,time.perf_counter()+.2)
        c.disconnect()


class EffectTests(unittest.TestCase):
    def test_christmas_phase_and_small_device_projection(self):
        engine = EffectsEngine()
        engine.set_mode(CHRISTMAS_MODE)
        frame = engine.frame(6.5, 1 / 120)
        self.assertEqual(engine.frame(6.5, 1 / 20), frame)
        self.assertNotEqual(engine.frame(6.6, 0.1), frame)
        self.assertGreater(len(set(frame)), 50)
        self.assertTrue(any(r > 100 and g < 40 for r, g, _ in frame))
        self.assertTrue(any(g > 60 and r < 40 for r, g, _ in frame))
        self.assertTrue(any(r > 140 and g > 85 for r, g, _ in frame))
        self.assertTrue(all(b <= min(r, g) for r, g, b in frame))
        self.assertEqual(resample_christmas(frame, 132), resample(frame, 132))
        self.assertNotEqual(resample_christmas(frame, 8), resample(frame, 8))
        self.assertNotEqual(resample_christmas(frame, 1), resample_christmas(engine.frame(11, 0), 1))
        engine.set_mode(5)
        self.assertFalse(engine.soft_resampling)
        engine.set_mode(CHRISTMAS_MODE)
        self.assertEqual(engine.frame(6.5, 0), frame)

    def test_arctic_temporal_phase_increment_independent_of_position(self):
        # Observe the actual sine arguments used by the renderer, including
        # nested modulation: checking a phase helper alone would miss this bug.
        engine = EffectsEngine(150)
        for now, dt in [(0, 1/60), (7, .25), (120, 2), (3600, .1)]:
            phases = []
            for stamp in [now, now+dt]:
                with patch('NoxxRGB_Sync.math.sin', wraps=math.sin) as sine:
                    engine.arctic(stamp)
                phases.append([call.args[0] for call in sine.call_args_list])
            channels = len(phases[0]) // engine.n
            self.assertEqual(len(phases[0]), channels*engine.n)
            for channel in range(channels):
                increments = [phases[1][i*channels+channel]-phases[0][i*channels+channel]
                              for i in range(engine.n)]
                with self.subTest(now=now, channel=channel):
                    self.assertLess(max(increments)-min(increments), 1e-10)
            self.assertNotEqual(engine.arctic(now), engine.arctic(now+dt))
            self.assertGreater(len(set(engine.arctic(now))), 50)

    def test_organic_temporal_phase_increment_independent_of_position(self):
        # All three actual palette phases must advance equally at LEDs 0..149,
        # including wraparound and thermal agitation at maximum heat.
        for mode in [0, 1, 6]:
            for now, dt in [(0, 1/60), (17, .25), (120, 2)]:
                engine = EffectsEngine(150); engine.set_mode(mode)
                thermal = ThermalController().map_temperature(100)
                phases = []
                frames = []
                for stamp, step in [(now, .02), (now+dt, dt)]:
                    with patch('NoxxRGB_Sync.sin16', wraps=sin16) as sine:
                        frames.append(engine.frame(stamp, step, thermal))
                    phases.append([call.args[0] for call in sine.call_args_list])
                self.assertEqual(len(phases[0]), 3*engine.n*2)
                for layer in range(3):
                    start = layer*engine.n*2
                    for channel in [0, 1]:
                        increments = [(phases[1][start+i*2+channel]-
                                       phases[0][start+i*2+channel]) & 0xFFFF
                                      for i in range(engine.n)]
                        with self.subTest(mode=mode, now=now, layer=layer, channel=channel):
                            self.assertEqual(len(set(increments)), 1)
                self.assertNotEqual(frames[0], frames[1])
                self.assertGreater(len(set(frames[0])), 10)

    def test_arctic_no_violet_and_per_device_light(self):
        e=EffectsEngine(150)
        for t in [0,3,15,30,120]:
            frame=e.arctic(t)
            self.assertTrue(all(r<=g<=b for r,g,b in frame))
            adjusted=enhance_arctic(frame,2.1,110)
            self.assertTrue(all(r<=g<=b for r,g,b in adjusted))
            self.assertGreater(sum(c[2] for c in adjusted),sum(c[2] for c in frame)*1.3)
            self.assertTrue(any(c[2]<250 for c in adjusted))
            self.assertEqual(enhance_arctic(frame),frame)
    def test_all_modes_dimensions_ranges(self):
        e=EffectsEngine(150)
        for mode in MODE_NAMES:
            e.set_mode(mode)
            frame=e.frame(1,1/120,ThermalController().map_temperature(72))
            self.assertEqual(len(frame),150)
            self.assertTrue(all(0<=c<=255 for rgb in frame for c in rgb))
            for count in [4,8,10,15,132,150]: self.assertEqual(len(resample(frame,count)),count)
    def test_fire_nature_same_phase_at_different_fps(self):
        for mode in [0,1]:
            states=[]
            for fps in [20,60,120]:
                e=EffectsEngine(20);e.set_mode(mode)
                for tick in range(1,fps*3+1):e.frame(tick/fps,1/fps)
                states.append((e.sci1,e.sci2,e.sci3))
            for actual in states[1:]:
                for a,b in zip(states[0],actual):self.assertAlmostEqual(a,b,places=6)
    def test_final_frames_same_at_different_simulation_fps(self):
        for mode in [0, 1, 5, 6]:
            frames = []
            for fps in [20, 60, 120]:
                e = EffectsEngine(150); e.set_mode(mode)
                thermal = ThermalController().map_temperature(67.5)
                for tick in range(1, fps*3+1):
                    frame = e.frame(tick/fps, 1/fps, thermal)
                frames.append(frame)
            with self.subTest(mode=mode):
                self.assertEqual(frames[0], frames[1])
                self.assertEqual(frames[0], frames[2])
    def test_arctic_same_time_same_frame(self):
        e=EffectsEngine(150);e.set_mode(5)
        self.assertEqual(e.frame(30,1/20),e.frame(30,1/120))
    def test_thermal_speed_continuous_and_capped(self):
        e=EffectsEngine(10);e.set_mode(6);c=ThermalController()
        for _ in range(60):e.frame(1,1/60,c.map_temperature(67.5))
        self.assertAlmostEqual(e.fire_time,1.4)
        self.assertEqual(c.map_temperature(100).speed_multiplier,1.8)


class MockBridge:
    def __init__(self):
        self.connected=False;self.frames=[];self.connections=0;self.fail_next=False
    def connect(self):self.connected=True;self.connections+=1
    def disconnect(self):self.connected=False
    def push(self,frame):
        if self.fail_next:self.fail_next=False;raise ConnectionError('test disconnect')
        self.frames.append(tuple(frame));return 456


class RuntimeTests(unittest.TestCase):
    def test_christmas_rebind_sends_current_pf360_and_asus_together(self):
        engine = EffectsEngine()
        engine.set_mode(CHRISTMAS_MODE)
        latest = LatestFrame()
        latest.publish(1, 1, engine.frame(1, 0), soft_resampling=True)
        colors = engine.frame(8, 0)
        latest.publish(2, 8, colors, soft_resampling=engine.soft_resampling)
        board_config = dict(CONFIG, pf360_zone_contains="Aura Addressable 1",
                            pf360_device_contains="ASUS TUF GAMING B550-PLUS WIFI II")
        bridge = OpenRGBBridge(board_config)
        bridge.client = NS()
        board = device('ASUS TUF GAMING B550-PLUS WIFI II', 12)
        board.leds = [NS(id=i) for i in range(12)]
        board.zones = [NS(name='Aura Addressable 1', leds=board.leds[:8]),
                       NS(name='Aura Mainboard', leds=board.leds[8:])]
        writes = []
        board.set_colors = lambda frame, fast: writes.append([(c.red, c.green, c.blue) for c in frame])
        with patch.object(bridge, 'ensure_direct'), patch('NoxxRGB_Sync.log'):
            worker = OpenRGBWorker(bridge, latest, threading.Event(), 30, lambda _: None, None, CONFIG)
            worker._bind([board])
        pf360 = fastled_typical_correction(resample_christmas(colors, 8))
        self.assertEqual(writes, [pf360 + resample(pf360, 4)])
        self.assertEqual(worker.last_sequence, 2)

    def test_output_cadence_does_not_advance_any_effect(self):
        for mode in MODE_NAMES:
            frames=[]
            for output_fps in [20,60,120]:
                random.seed(42)
                e=EffectsEngine(30);e.set_mode(mode)
                bridge=MockBridge();latest=LatestFrame()
                worker=OutputWorker(bridge,latest,threading.Event(),output_fps,lambda _:None)
                for tick in range(1,121):
                    colors=e.frame(tick/120,1/120,ThermalController().map_temperature(67.5))
                    latest.publish(tick,tick/120,colors)
                    if tick % max(1,120//output_fps)==0:
                        worker.send_at=0;worker.send_latest(time.perf_counter())
                frames.append(colors)
            self.assertEqual(frames[0],frames[1]);self.assertEqual(frames[0],frames[2])
    def test_latest_frame_wins(self):
        latest=LatestFrame()
        for i in range(1,101):latest.publish(i,i,[(i,0,0)])
        bridge=MockBridge();worker=OutputWorker(bridge,latest,threading.Event(),60,lambda _:None)
        worker.send_latest(time.perf_counter())
        self.assertEqual(bridge.frames,[((100,0,0),)])
        self.assertEqual(worker.last_sequence,100)
    def test_reconnect_worker_and_current_frame(self):
        first_sent = threading.Event()
        current_sent = threading.Event()

        class RecordingBridge(MockBridge):
            def push(self, frame):
                size = super().push(frame)
                if self.connections == 1:
                    first_sent.set()
                elif self.connections == 2 and self.frames[-1] == ((100,42,0),):
                    current_sent.set()
                return size

        bridge = RecordingBridge()
        latest = LatestFrame()
        stop = threading.Event()
        worker = OutputWorker(bridge, latest, stop, 120, lambda _: None)
        latest.publish(1, 0, [(1,2,3)])
        thread = threading.Thread(target=worker.run)
        thread.start()
        try:
            self.assertTrue(first_sent.wait(1), "Initial frame was not sent")
            self.assertEqual(bridge.frames[0], ((1,2,3),))
            worker.reconnect.set()
            latest.publish(2, 1, [(100,42,0)])
            # connect() may finish before the next permitted send deadline.
            self.assertTrue(current_sent.wait(1), "Missing current frame on connection 2")
        finally:
            stop.set()
            thread.join(1)
        self.assertEqual(bridge.connections, 2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(worker.failures, 0)
        self.assertEqual(worker.last_sequence, 2)
        self.assertEqual(bridge.frames[-1], ((100,42,0),))
    def test_simulation_continues_without_either_device(self):
        engine=EffectsEngine(20);engine.set_mode(5)
        provider=NS(read=lambda:None,close=lambda:None)
        r=Runtime(engine,None,None,None,dict(CONFIG,simulation_fps=60),lambda _:None,provider)
        thread=threading.Thread(target=r.simulate);thread.start()
        time.sleep(.15);r.stop.set();thread.join(1)
        self.assertGreater(r.latest.get().sequence,4)
    def test_openrgb_rebind_uses_current_thermal_frame(self):
        latest=LatestFrame();latest.publish(10,10,[(200,50,0)]*150)
        bridge=NS(bind=lambda ds:latest.publish(11,11,[(220,60,0)]*150),
                  push=lambda frame:frames.append(frame),client=None)
        frames=[]
        worker=OpenRGBWorker(bridge,latest,threading.Event(),30,lambda _:None,None,{'openrgb_required_devices':[]})
        worker._bind([device()])
        self.assertEqual(frames[-1][0],(220,60,0));self.assertEqual(worker.last_sequence,11)


if __name__ == '__main__':unittest.main(verbosity=2)
