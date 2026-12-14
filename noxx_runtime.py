"""One simulation clock, independent latest-frame outputs, bounded recovery."""
from collections import Counter
from dataclasses import dataclass
import threading
import time
from noxx_openrgb import RazerRecovery, TopologyChanged, fingerprint, identity, is_razer
from noxx_thermal import LibreHardwareMonitorProvider, ThermalController
from noxx_keyboard import mask_is_active
from noxx_power import PowerState, WindowsPowerMonitor, EffectClock, PBT_APMRESUMEAUTOMATIC


@dataclass(frozen=True)
class Frame:
    sequence: int
    timestamp: float
    colors: tuple
    razer_blackout: bool = False
    soft_resampling: bool = False


class LatestFrame:
    def __init__(self):
        self.lock = threading.Lock()
        self.value = None

    def publish(self, sequence, timestamp, colors, razer_blackout=False, soft_resampling=False):
        frame = Frame(sequence, timestamp, tuple(colors), razer_blackout, soft_resampling)
        with self.lock:
            self.value = frame

    def get(self):
        with self.lock:
            return self.value


class Metrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.start = time.perf_counter()
        self.count = self.drops = self.errors = self.bytes = 0
        self.duration = self.maximum = 0.0
        self.window = []

    def record(self, duration=0, size=0, drops=0):
        with self.lock:
            self.count += 1
            self.drops += max(0, drops)
            self.bytes += size
            self.duration += duration
            self.maximum = max(self.maximum, duration)
            now = time.perf_counter()
            self.window.append(now)
            self.window = [x for x in self.window if now-x < 5]

    def error(self):
        with self.lock:
            self.errors += 1

    def snapshot(self):
        with self.lock:
            now = time.perf_counter()
            elapsed = max(0.001, now-self.start)
            recent = [x for x in self.window if now-x < 5]
            return {"frames": self.count, "fps": len(recent)/min(5, elapsed),
                    "average_fps": self.count/elapsed, "drops": self.drops, "errors": self.errors,
                    "bytes_per_second": self.bytes/elapsed,
                    "write_ms": 1000*self.duration/max(1, self.count), "max_write_ms": 1000*self.maximum}


class OutputWorker:
    def __init__(self, bridge, latest, stop, fps, log, power=None):
        self.bridge, self.latest, self.stop, self.fps, self.log = bridge, latest, stop, fps, log
        self.reconnect = threading.Event()
        self.rearm = threading.Event()
        self.metrics = Metrics()
        self.last_sequence = 0
        self.status = "connexion en cours"
        self.retry_at = self.send_at = 0.0
        self.failures = 0
        self.power = power or PowerState()
        self.power_generation = 0
        self.blackout_until = 0.0
        self.resume_pending = False

    def io_allowed(self):
        state = self.power.snapshot()
        if state.generation != self.power_generation or self.stop.is_set():
            return False
        if state.suspended:
            return time.perf_counter() < self.blackout_until
        return time.perf_counter() >= state.ready_at

    def check_power(self):
        if not self.io_allowed():
            raise InterruptedError('Transition veille/réveil')

    def on_resume(self, now, state):
        self.retry_at = state.ready_at
        self.send_at = self.last_sequence = self.failures = 0
        self.resume_pending = True
        self.reconnect.clear()

    def power_gate(self, now):
        state = self.power.snapshot()
        if state.generation != self.power_generation:
            self.power_generation = state.generation
            try:
                if state.suspended:
                    self.blackout_until = state.changed_at+self.power.blackout_seconds
                    if now < self.blackout_until:
                        try:
                            # Uses bound controllers only, never connects or
                            # rescans. Executed by the sole owner of this output.
                            self.bridge.blackout(self.blackout_until)
                        except Exception as exc:
                            self.log(f'Noir avant veille ({type(self.bridge).__name__}) : {exc}')
                    self.status = 'en veille'
            finally:
                self.blackout_until = 0
                try:
                    self.bridge.disconnect()  # discard even without a suspend notification
                except Exception as exc:
                    self.log(f'Fermeture après veille ({type(self.bridge).__name__}) : {exc}')
            if not state.suspended:
                self.on_resume(now, state)
        # Re-read: resume may arrive while a bounded blackout/write completes.
        state = self.power.snapshot()
        blocked = (state.generation != self.power_generation or state.suspended or now < state.ready_at)
        if not state.suspended and now < state.ready_at:
            self.status = 'réveil : stabilisation du matériel'
        return blocked

    def send_latest(self, now):
        self.check_power()
        frame = self.latest.get()
        if now < self.send_at:
            return
        if frame is None or frame.sequence == self.last_sequence:
            self.send_at = now + 0.005
            return
        start = time.perf_counter()
        self.bridge.razer_blackout = frame.razer_blackout
        self.bridge.soft_resampling = frame.soft_resampling
        size = self.bridge.push(frame.colors)
        self.check_power()
        if size == 0:
            self.send_at = now + 0.002
            return
        self.metrics.record(time.perf_counter()-start, size or 0,
                            frame.sequence-self.last_sequence-1 if self.last_sequence else 0)
        self.last_sequence = frame.sequence
        self.failures = 0
        if self.resume_pending:
            self.resume_pending = False
            self.log(f'Frame courante restaurée ({type(self.bridge).__name__})')
        fps = min(self.fps, getattr(self.bridge, "max_fps", self.fps))
        # Never catch up old frames. A slow write moves the next deadline ahead.
        period = 1/max(1, fps)
        self.send_at = max(self.send_at + period, now if now-self.send_at < period else now+period)

    def failed(self, exc):
        try:
            self.bridge.disconnect()
        except Exception as close_error:
            self.log(f"Fermeture {type(self.bridge).__name__} : {close_error}")
        self.metrics.error()
        self.failures += 1
        self.status = str(exc) or type(exc).__name__
        self.retry_at = time.perf_counter() + min(30, 2**min(5, self.failures))
        if self.failures <= 2 or self.failures % 10 == 0:
            self.log(f"{type(self.bridge).__name__}: {self.status}")

    def run(self):
        self.bridge.stop_event = self.stop
        self.bridge.io_guard = self.io_allowed
        try:
            while not self.stop.is_set():
                now = time.perf_counter()
                try:
                    if self.power_gate(now):
                        self.stop.wait(.05)
                        continue
                    if self.reconnect.is_set():
                        self.reconnect.clear()
                        self.bridge.disconnect()
                        self.retry_at = 0
                    if not self.bridge.connected and now >= self.retry_at:
                        self.bridge.connect()
                        self.last_sequence = 0
                        self.status = "connecté"
                    if self.bridge.connected:
                        self.send_latest(time.perf_counter())
                except Exception as exc:
                    if self.stop.is_set():
                        break
                    if self.power.snapshot().generation != self.power_generation:
                        continue
                    self.failed(exc)
                delay = max(0.0, min(0.25, self.send_at-time.perf_counter())) if self.bridge.connected else 0.25
                self.stop.wait(delay)
        finally:
            self.bridge.disconnect()


class OpenRGBWorker(OutputWorker):
    def __init__(self, bridge, latest, stop, fps, log, watcher, config, power=None):
        super().__init__(bridge, latest, stop, fps, log, power)
        self.recovery = RazerRecovery(config)
        self.watcher, self.config = watcher, config
        self.hid_at = self.inventory_at = 0.0
        self.candidate = None
        self.candidate_since = 0.0
        self.started = False

    def on_resume(self, now, state):
        super().on_resume(now, state)
        self.recovery.begin_resume(state.changed_at, state.ready_at)
        self.hid_at = self.inventory_at = 0
        self.candidate = None
        self.rearm.clear()

    def _bind(self, devices):
        self.check_power()
        self.bridge.bind(devices)
        self.check_power()
        self.last_sequence = 0
        self.send_at = 0
        self.failures = 0
        self.status = "connecté" if getattr(self.bridge, "bound", True) else "aucune sortie sélectionnée"
        controlled = getattr(self.bridge, "extra_devices", devices)
        board = getattr(self.bridge, "pf_device", None)
        self.recovery.expected = Counter(identity(d) for d in controlled if not is_razer(d))
        if board is not None:
            self.recovery.expected[identity(board)] += 1
        self.log('Contrôleurs rebindés')
        if getattr(self.bridge, "bound", True):
            self.send_latest(time.perf_counter())
        else:
            self.resume_pending = False  # sample AFTER Direct/rebind, never cached pre-rescan

    def _inventory(self, now, recovering):
        devices = self.bridge.inventory()
        self.check_power()  # reject inventory received across a suspend/resume
        stamp = time.perf_counter()
        if recovering:
            ready = self.recovery.inventory(devices, stamp)
        else:
            sig = fingerprint(devices)
            if sig != self.candidate:
                self.candidate, self.candidate_since = sig, stamp
            ready = stamp-self.candidate_since >= self.recovery.list_quiet
        if ready:
            try:
                self._bind(devices)
            except Exception:
                if recovering:
                    self.recovery.state = "listing"
                raise
            self.started = True
            if (self.recovery.state in ("idle", "recovered") and self.recovery.hid
                    and not any(is_razer(d) for d in devices)):
                self.recovery.begin(stamp)
            if recovering:
                self.log(f"OpenRGB récupéré : {len(devices)} contrôleurs, Razer 132 LED vérifié={self.recovery.expect_razer}")
        self.inventory_at = stamp + (2 if self.bridge.bound else 0.5)

    def run(self):
        self.bridge.stop_event = self.stop
        self.bridge.io_guard = self.io_allowed
        try:
            while not self.stop.is_set():
                now = time.perf_counter()
                r = self.recovery
                try:
                    if self.power_gate(now):
                        self.stop.wait(.05)
                        continue
                    if now >= self.hid_at and self.config.get("openrgb_hotplug_rescan", True):
                        self.hid_at = now + max(0.25, float(self.config.get("openrgb_hotplug_poll_s", 0.5)))
                        removed = r.observe_hid(self.watcher.snapshot() if self.watcher else None, now)
                        if removed:
                            self.bridge.invalidate_razer()
                            self.log("Razer HID disparu/modifié : référence invalidée")
                    if self.reconnect.is_set():
                        self.reconnect.clear()
                        r.begin(now, expect_razer=bool(r.hid))
                    action = r.action(now)
                    if action == "rescan":
                        # All IDs become suspect as soon as the global scan starts.
                        self.bridge.disconnect()
                        r.rescanned(now)
                        try:
                            self.check_power()
                            if self.resume_pending:
                                self.log('OpenRGB : rescan après réveil')
                            protocol = self.bridge.request_server_rescan()
                            if protocol is not None and protocol < 5:
                                self.log("SDK OpenRGB sans rescan : nouvel inventaire de la liste du serveur")
                            else:
                                self.log(f"OpenRGB rescan {r.attempts}/{len(r.backoffs)+1}, HID stables")
                        except Exception as exc:
                            r.retry(time.perf_counter())
                            self.status = f"rescan : {exc}"
                        self.candidate = None
                    elif action == "poll":
                        try:
                            self._inventory(now, True)
                        except Exception as exc:
                            self.bridge.disconnect()
                            self.status = str(exc)
                            r.poll_failed(time.perf_counter())
                        if r.state == "exhausted":
                            self.log("Récupération Razer épuisée : plus de rescans avant nouvel événement HID/Reconnecter")
                    elif self.resume_pending and r.state == 'recovered' and self.bridge.bound:
                        # A valid rebind may precede the first simulation frame.
                        self.send_latest(time.perf_counter())
                    elif r.state not in ("settling", "listing") and not self.resume_pending:
                        # Normal inventory polling also detects manual OpenRGB scans.
                        if self.bridge.client and self.bridge.client.poll_changed():
                            self.bridge.clear_bindings()
                            self.candidate = None
                            self.inventory_at = 0
                        if now >= max(self.inventory_at, self.retry_at):
                            if self.bridge.bound:
                                old_sig = fingerprint(self.bridge.client.devices)
                                devices = self.bridge.inventory()
                                if fingerprint(devices) != old_sig:
                                    self.bridge.clear_bindings()
                                    self.candidate = None
                                else:
                                    # Fresh Device objects after every inventory.
                                    self.bridge.bind(devices, direct=False)
                                self.inventory_at = time.perf_counter() + 2
                            else:
                                self._inventory(now, False)
                        if self.bridge.bound:
                            # HID gone means no writes to the stale Razer even if
                            # the server continues advertising its old controller.
                            if r.hid is not None and (not r.hid or r.state == "hid_stabilizing"):
                                self.bridge.invalidate_razer()
                            if self.rearm.is_set():
                                self.rearm.clear()
                                if getattr(self.bridge, "pf_device", None) is not None:
                                    self.bridge.rearm_asus_direct()
                                self.last_sequence = 0
                                self.send_at = 0
                            self.send_latest(time.perf_counter())
                    if r.state == 'exhausted' and self.resume_pending:
                        self.log('Reprise OpenRGB incomplète : essais épuisés ; seules les références '
                                 'fraîches des contrôleurs disponibles pourront être utilisées')
                        # Preserve ordinary discovery (including a later manual
                        # OpenRGB rescan), without falsely reporting full recovery.
                        self.resume_pending = False
                    if r.state not in ("idle", "recovered"):
                        self.status = f"Razer : {r.state} ({r.attempts}/{len(r.backoffs)+1})"
                except Exception as exc:
                    if self.stop.is_set():
                        break
                    if self.power.snapshot().generation != self.power_generation:
                        continue
                    self.failed(exc)
                    self.candidate = None
                delay = max(0.002, min(0.05, self.send_at-time.perf_counter())) if self.bridge.bound else 0.1
                self.stop.wait(delay)
        finally:
            self.bridge.disconnect()


class Runtime:
    def __init__(self, engine, arduino, bridge, watcher, config, log, provider=None):
        self.engine, self.config, self.log = engine, config, log
        self.stop = threading.Event()
        self.power = PowerState(config.get('windows_power'))
        self.power_monitor = WindowsPowerMonitor(self.power, self.stop, log)
        self.latest = LatestFrame()
        self.metrics = Metrics()
        self.thermal = ThermalController(config.get("temperature_reactive"))
        self.provider = provider or LibreHardwareMonitorProvider(
            config.get("temperature_helper_dir"), redetect_seconds=self.thermal.config["redetect_seconds"])
        self.mode = engine.mode
        self.arduino = OutputWorker(arduino, self.latest, self.stop, float(config.get("arduino_fps", 60)), log, self.power)
        self.openrgb = OpenRGBWorker(bridge, self.latest, self.stop, float(config.get("openrgb_fps", 30)), log, watcher, config, self.power)
        self.threads = []

    def start(self):
        for name, target in (("Windows power", self.power_monitor.run), ("simulation", self.simulate), ("Arduino output", self.arduino.run),
                             ("OpenRGB output", self.openrgb.run), ("CPU temperature", self.temperature_loop)):
            thread = threading.Thread(name="Noxx " + name, target=target, daemon=False)
            self.threads.append(thread)
            thread.start()

    def temperature_loop(self):
        next_report = time.perf_counter() + 10
        power_generation = 0
        try:
            while not self.stop.is_set():
                power = self.power.snapshot()
                if power.suspended:
                    self.stop.wait(.1)
                    continue
                if power.generation != power_generation:
                    power_generation = power.generation
                    self.thermal.resume(time.perf_counter())
                    self.provider.close()
                    # Public providers need only read/close; the local helper
                    # will start fresh rather than returning a pre-sleep sample.
                if time.perf_counter() < power.ready_at:
                    self.stop.wait(.1)
                    continue
                reading = None
                if self.thermal.config["enabled"]:
                    try:
                        reading = self.provider.read()
                    except Exception as exc:
                        self.log(f"Capteur CPU: {exc}")
                if self.power.snapshot().generation != power.generation:
                    continue
                self.thermal.update(reading, time.perf_counter())
                if time.perf_counter() >= next_report:
                    self.log(f"Mesures : {self.snapshot()}")
                    next_report = time.perf_counter() + 10
                self.stop.wait(max(0.25, self.thermal.config["poll_seconds"]))
        finally:
            self.provider.close()

    def simulate(self):
        fps = max(20, min(240, float(self.config.get("simulation_fps", 120))))
        period = 1/fps
        next_frame = time.perf_counter()
        clock = EffectClock(next_frame)
        sequence = 0
        while not self.stop.is_set():
            now = time.perf_counter()
            if self.stop.wait(max(0, next_frame-now)):
                break
            now = time.perf_counter()
            power = self.power.snapshot()
            if (now-clock.last > float(self.config.get('resume_rearm_gap_s', 3))
                    and not power.suspended and power.generation == clock.generation):
                # Fallback for missed native notifications, same recovery path.
                self.power.notify(PBT_APMRESUMEAUTOMATIC, now, force=True)
                power = self.power.snapshot()
            effect_time, dt = clock.step(now, power)
            if power.suspended:
                self.stop.wait(.05)
                next_frame = time.perf_counter()
                continue
            self.engine.set_mode(self.mode)
            thermal = self.thermal.render_snapshot(now)
            colors = self.engine.frame(effect_time, dt, thermal)
            sequence += 1
            self.latest.publish(sequence, now, colors, mask_is_active(self.engine.mode, thermal.fire_active),
                                self.engine.soft_resampling)
            self.metrics.record(time.perf_counter()-now)
            next_frame = max(next_frame+period, time.perf_counter())

    def reconnect(self):
        self.arduino.reconnect.set()
        self.openrgb.reconnect.set()

    def snapshot(self):
        return {"simulation": self.metrics.snapshot(), "arduino": self.arduino.metrics.snapshot(),
                "openrgb": self.openrgb.metrics.snapshot(), "cpu": self.thermal.snapshot().__dict__,
                "power": {**self.power.snapshot().__dict__, "native_notifications": self.power_monitor.available}}

    def close(self, timeout=12):
        self.stop.set()
        deadline = time.perf_counter()+timeout
        for thread in self.threads:
            thread.join(max(0, deadline-time.perf_counter()))
        return not any(t.is_alive() for t in self.threads)
