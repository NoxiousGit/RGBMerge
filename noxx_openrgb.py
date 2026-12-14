"""Bounded SDK transport using the controller parser from openrgb-python 0.3.6.

One output thread owns the socket. Notifications invalidate an entire generation;
they are never treated as proof that USB detection has finished.
"""
import select
import socket
import struct
import time
from collections import Counter
from openrgb.orgb import Device
from openrgb.utils import ControllerData


class TopologyChanged(RuntimeError):
    pass


def identity(device):
    meta = device.metadata
    # Two identical DIMMs have distinct I2C locations. USB serial survives replug.
    serial = str(getattr(meta, "serial", "") or "").strip()
    location = str(getattr(meta, "location", "") or "").strip().casefold()
    return (device.name.casefold(), str(device.type),
            str(getattr(meta, "vendor", "")).casefold(), serial or location)


def is_razer(device):
    return "blackwidow" in device.name.casefold() and len(device.leds) == 132


def fingerprint(devices):
    # Include order/IDs for generation validation, never for identity matching.
    return tuple((identity(d), d.id, len(d.leds),
                  tuple((z.name, len(z.leds)) for z in d.zones)) for d in devices)


class SDKClient:
    """Only the SDK v4 subset needed by Device is exposed; rescan negotiates v5.

    0.3.6's NetworkClient.read() uses a single recv for headers and recursively
    reads after DEVICE_LIST_UPDATED. This adapter handles fragmentation, EOF,
    deadlines and notifications explicitly, while retaining its Device/mappings.
    """
    def __init__(self, host, port, name="NoxxRGB Sync", protocol=4, timeout=2.0, io_guard=None):
        self.io_guard = io_guard
        self.sock = socket.create_connection((host, int(port)), timeout=timeout)
        self.timeout = timeout
        self._protocol_version = protocol
        self.changed = False
        self.devices = []
        self.comms = self
        self.pending = None
        self.stop_event = None
        try:
            self.sock.settimeout(timeout)
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            version = self.request(40, struct.pack("<I", protocol))
            self._protocol_version = min(protocol, struct.unpack("<I", version)[0])
            self.send_packet(50, name.encode() + b"\0")
        except Exception:
            self.disconnect()
            raise

    def disconnect(self):
        sock, self.sock = self.sock, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    def _exact(self, size, deadline):
        out = bytearray()
        while len(out) < size:
            self._check_power()
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise TimeoutError("SDK read deadline")
            self.sock.settimeout(min(self.timeout, remaining))
            chunk = self.sock.recv(size - len(out))
            if not chunk:
                raise ConnectionError("OpenRGB closed the socket")
            out.extend(chunk)
        return bytes(out)

    def _packet(self, deadline):
        magic, dev, kind, size = struct.unpack("<4sIII", self._exact(16, deadline))
        if magic != b"ORGB" or size > 4 * 1024 * 1024:
            raise ValueError("Invalid SDK header")
        return dev, kind, self._exact(size, deadline)

    def send_packet(self, kind, data=b"", device=0):
        self._check_power()
        self.sock.settimeout(self.timeout)
        self.sock.sendall(struct.pack("<4sIII", b"ORGB", device, int(kind), len(data)) + data)

    def _check_power(self):
        guard = getattr(self, 'io_guard', None)
        if guard is not None and not guard():
            raise InterruptedError('Transition veille/réveil : génération SDK invalidée')

    def request(self, kind, data=b"", device=0):
        deadline = time.perf_counter() + self.timeout
        self.send_packet(kind, data, device)
        while True:
            dev, packet, payload = self._packet(deadline)
            if packet == 100:
                self.changed = True
                continue
            if packet != kind or dev != device:
                raise ValueError(f"Unexpected SDK packet {packet}/{dev}")
            return payload

    def poll_changed(self):
        # At most 32 messages per turn. No receive thread mutates Device objects.
        for _ in range(32):
            if not select.select([self.sock], [], [], 0)[0]:
                break
            _dev, kind, _data = self._packet(time.perf_counter() + self.timeout)
            if kind != 100:
                raise ValueError(f"Unexpected unsolicited SDK packet {kind}")
            self.changed = True
        return self.changed

    def snapshot(self):
        self.changed = False
        count = struct.unpack("<I", self.request(0))[0]
        if count > 128:
            raise ValueError("Unexpected controller count")
        devices = []
        deadline = time.perf_counter() + 8.0
        for device_id in range(count):
            if self.stop_event is not None and self.stop_event.is_set():
                raise InterruptedError("OpenRGB shutdown")
            if time.perf_counter() > deadline:
                raise TimeoutError("Controller inventory deadline")
            data = self.request(1, struct.pack("<I", self._protocol_version), device_id)
            devices.append(Device(ControllerData.unpack(data, self._protocol_version), device_id, self))
        after = struct.unpack("<I", self.request(0))[0]
        if self.changed or after != count:
            raise TopologyChanged("Controller inventory changed during enumeration")
        self.devices = devices
        return devices

    def send_header(self, device_id, packet_type, packet_size, release_lock=True):
        if self.changed:
            raise TopologyChanged("Stale OpenRGB references")
        if packet_size:
            self.pending = (device_id, packet_type, packet_size)
        else:
            self.send_packet(packet_type, device=device_id)

    def send_data(self, data, release_lock=True):
        device_id, kind, size = self.pending
        self.pending = None
        if size != len(data):
            raise ValueError("SDK payload size mismatch")
        self.send_packet(kind, data, device_id)

    def requestDeviceData(self, device_id):
        old = next(d for d in self.devices if d.id == device_id)
        data = ControllerData.unpack(self.request(1, struct.pack("<I", self._protocol_version), device_id), self._protocol_version)
        fresh = Device(data, device_id, self)
        if self.changed or fingerprint([old]) != fingerprint([fresh]):
            self.changed = True
            raise TopologyChanged("Identity changed while setting Direct mode")
        old._update(data)


class RazerRecovery:
    """Clock-driven, finite hot-plug transaction; independent of all I/O."""
    def __init__(self, config):
        self.quiet = max(1.0, float(config.get("openrgb_hid_stable_s", 3.0)))
        self.settle = max(1.0, float(config.get("openrgb_rescan_settle_s", 3.0)))
        self.list_quiet = max(0.5, float(config.get("openrgb_list_stable_s", 1.5)))
        self.timeout = max(4.0, float(config.get("openrgb_list_timeout_s", 12.0)))
        self.backoffs = tuple(config.get("openrgb_rescan_backoff_s", [2, 4, 8, 12]))
        self.state = "idle"
        self.hid = None
        self.hid_since = 0.0
        self.required_interfaces = set()
        self.attempts = 0
        self.due = 0.0
        self.deadline = 0.0
        self.signature = None
        self.signature_since = 0.0
        self.expect_razer = False
        self.expected = Counter()
        self.system_resume = False
        self.resume_not_before = 0.0
        self.required_devices = config.get("openrgb_required_devices", [])

    @staticmethod
    def interfaces(paths):
        # MI_xx proves that all composite interfaces returned; RawInput may
        # create several collections for a single interface.
        import re
        return {m.group(0) for p in paths for m in re.finditer(r"MI_[0-9A-F]{2}", p.upper())}

    def observe_hid(self, paths, now):
        if paths is None:
            return False
        paths = frozenset(p for p in paths if "VID_1532&PID_0209" in p.upper())
        if paths == self.hid:
            return False
        previous = self.hid
        self.hid = paths
        self.hid_since = now
        self.signature = None
        # The known Blackwidow exposes MI_00/01/02. Also remember any observed
        # interfaces; do not require old instance paths after a new USB port.
        if paths:
            self.required_interfaces |= self.interfaces(paths) | {"MI_00", "MI_01", "MI_02"}
        removed = previous is not None and bool(previous - paths)
        if self.system_resume and self.state not in ('idle', 'recovered', 'exhausted'):
            # USB disappearance must not cancel recovery of RAM/Aura/SMBus,
            # restart its retry budget, or trigger a rescan before the delay.
            self.expect_razer = bool(paths)
        elif previous is not None:
            self.attempts = 0
            self.expect_razer = bool(paths)
            self.state = "hid_stabilizing" if paths else "absent"
        return removed

    def begin(self, now, expect_razer=True):
        self.system_resume = False
        self.attempts = 0
        self.expect_razer = expect_razer
        self.state = "hid_stabilizing"
        self.hid_since = now
        self.signature = None

    def begin_resume(self, now, ready_at):
        self.begin(now, expect_razer=bool(self.hid))
        self.system_resume = True
        self.resume_not_before = ready_at

    def action(self, now):
        if self.state == "hid_stabilizing":
            if self.system_resume:
                if now >= self.resume_not_before and (not self.hid or now-self.hid_since >= self.quiet):
                    return 'rescan'
                return None
            complete = self.hid is None or not self.expect_razer or (
                bool(self.hid) and self.required_interfaces <= self.interfaces(self.hid))
            if complete and now - self.hid_since >= self.quiet:
                return "rescan"
        if self.state == "backoff" and now >= self.due:
            return "rescan"
        if self.state in ("settling", "listing") and now >= self.due:
            self.state = "listing"
            return "poll"
        return None

    def rescanned(self, now):
        self.attempts += 1
        self.state = "settling"
        self.due = now + self.settle
        self.deadline = self.due + self.timeout
        self.signature = None

    def inventory(self, devices, now):
        sig = fingerprint(devices)
        if sig != self.signature:
            self.signature, self.signature_since = sig, now
        present = Counter(identity(d) for d in devices if not is_razer(d))
        complete = all(present[k] >= n for k, n in self.expected.items())
        for spec in self.required_devices:
            complete &= sum(spec["contains"].casefold() in d.name.casefold()
                            and len(d.leds) == spec["leds"] for d in devices) >= spec["count"]
        complete &= not self.expect_razer or any(is_razer(d) for d in devices)
        stable = now - self.signature_since >= self.list_quiet
        if complete and stable:
            self.state = "recovered"
            return True
        self.poll_failed(now)
        return False

    def poll_failed(self, now):
        self.due = now + 0.5
        if now >= self.deadline:
            self.retry(now)

    def retry(self, now):
        self.signature = None
        if self.attempts <= len(self.backoffs):
            self.state = "backoff"
            self.due = now + self.backoffs[max(0, self.attempts - 1)]
        else:
            self.state = "exhausted"
