"""Single-owner Adalight link, with optional post-show CRC acknowledgements."""
import binascii
import threading
import time
import serial
from serial.tools import list_ports


class SerialOutput:
    def __init__(self, config, resample, log):
        self.config, self.resample, self.log = config, resample, log
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.serial_port = None
        self.port = None
        self.num_leds = int(config["arduino_leds"])
        self.baud = 115200
        self.ack = False
        self.ready_at = 0.0
        self.acknowledged = 0
        self.crc_errors = 0
        self.io_guard = None
        if not 1 <= self.num_leds <= 65536:
            raise ValueError("Adalight requires 1–65536 LEDs")
        count = self.num_leds - 1
        if config.get("adalight_exact_count", False):
            if self.num_leds == 65536:
                raise ValueError("Exact count cannot encode 65536 LEDs")
            count = self.num_leds
        self.header = b"Ada" + bytes([count >> 8, count & 255, (count >> 8) ^ (count & 255) ^ 0x55])

    @property
    def connected(self):
        with self.lock:
            return self.serial_port is not None and self.serial_port.is_open

    def detect_port(self):
        fixed = str(self.config.get("arduino_port", "")).strip()
        if fixed:
            return fixed
        def hexval(v):
            return v if isinstance(v, int) else int(str(v), 16)
        vid = hexval(self.config.get("arduino_vid", "2341"))
        pid = hexval(self.config.get("arduino_pid", "0043"))
        matches = [p for p in list_ports.comports() if p.vid == vid and p.pid == pid]
        wanted = str(self.config.get("arduino_serial_number", ""))
        if wanted:
            matches = [p for p in matches if p.serial_number == wanted]
        if len(matches) != 1:
            raise RuntimeError(f"Arduino VID_{vid:04X}/PID_{pid:04X}: {len(matches)} correspondance(s)")
        return matches[0].device

    def disconnect(self):
        with self.lock:
            port, self.serial_port = self.serial_port, None
            self.port = None
            self.ack = False
            if port is not None:
                port.close()

    def _write_all(self, port, payload):
        offset = 0
        deadline = time.perf_counter() + 0.3
        while offset < len(payload):
            if self.io_guard is not None and not self.io_guard():
                raise InterruptedError('Transition veille/réveil Arduino')
            if self.stop_event.is_set() or time.perf_counter() >= deadline:
                raise TimeoutError("Écriture série interrompue")
            written = port.write(memoryview(payload)[offset:])
            if not written:
                raise TimeoutError("Écriture série sans progression")
            offset += written

    def connect(self):
        with self.lock:
            self.disconnect()
            name = self.detect_port()
            port = serial.Serial(port=None, baudrate=115200, timeout=0.12,
                                 write_timeout=0.25, xonxoff=False, rtscts=False, dsrdtr=False)
            port.dtr = False
            port.rts = False
            port.port = name
            try:
                port.open()
                try:
                    port.set_buffer_size(rx_size=4096, tx_size=max(512, int(self.config.get("arduino_tx_buffer", 512))))
                except (AttributeError, NotImplementedError, OSError):
                    pass
                if self.stop_event.wait(float(self.config.get("arduino_open_delay_s", 2))):
                    raise InterruptedError("Arrêt pendant ouverture Arduino")
                desired = int(self.config.get("arduino_baud", 115200))
                # Opening may reset the Uno to 115200, or leave its negotiated
                # rate intact. Probe the known protocol, never transmit pixels
                # at an unconfirmed high baud rate.
                found = False
                for baud in dict.fromkeys([115200, desired, 500000, 1000000, 2000000]):
                    port.baudrate = baud
                    port.reset_input_buffer()
                    self._write_all(port, b"N")
                    reply = port.read_until(b"\n", 96)
                    if b"NOXX2 ACK CRC16" in reply:
                        found = True
                        break
                self.ack = found
                if found:
                    rates = {115200: b"0", 500000: b"1", 1000000: b"2", 2000000: b"3"}
                    if desired not in rates:
                        raise ValueError("Uno rates: 115200, 500000, 1000000, 2000000")
                    if port.baudrate != desired:
                        self._write_all(port, b"B" + rates[desired])
                        if b"BAUD" not in port.read_until(b"\n", 96):
                            raise RuntimeError("Changement de baudrate non confirmé")
                        port.baudrate = desired
                        # Firmware waits 30 ms after the handshake, outside render.
                        if self.stop_event.wait(0.06):
                            raise InterruptedError("Arrêt")
                        self._write_all(port, b"N")
                        if b"NOXX2 ACK CRC16" not in port.read_until(b"\n", 96):
                            raise RuntimeError("Firmware silencieux au baudrate demandé")
                else:
                    port.baudrate = 115200
                    self.log("Firmware Adalight historique : repli sûr à 115200, sans ACK")
                port.reset_input_buffer()
                self.serial_port, self.port, self.baud = port, name, port.baudrate
                self.ready_at = time.perf_counter()
                self.log(f"Arduino connecté : {name}, {self.baud} bauds, ACK/CRC={self.ack}")
            except Exception:
                port.close()
                raise

    @property
    def max_fps(self):
        if self.ack:
            return float(self.config.get("arduino_fps", 60))
        # 8N1 wire time + WS2812 show (4.5 ms) + USB scheduling margin.
        return min(float(self.config.get("arduino_fps", 60)),
                   1 / ((6 + 3*self.num_leds)*10/self.baud + self.num_leds*0.00003 + 0.006))

    def blackout(self, deadline):
        if self.connected and time.perf_counter() < deadline:
            self.push([(0, 0, 0)]*self.num_leds)

    def push(self, frame):
        with self.lock:
            port = self.serial_port  # local reference under the same lock as close
            if port is None or not port.is_open:
                raise RuntimeError("Arduino série non connecté")
            if time.perf_counter() < self.ready_at:
                return 0
            data = bytes(max(0, min(255, int(c))) for rgb in self.resample(frame, self.num_leds) for c in rgb)
            payload = self.header + data
            if port.out_waiting:
                return 0  # one outstanding frame maximum, no driver queue growth
            started = time.perf_counter()
            self._write_all(port, payload)
            if self.ack:
                reply = port.read(5)
                expected = b"NXA" + binascii.crc_hqx(data, 0xFFFF).to_bytes(2, "big")
                if reply != expected:
                    self.crc_errors += 1
                    raise RuntimeError(f"ACK/CRC Arduino invalide ({reply.hex()})")
                self.acknowledged += 1
                self.ready_at = time.perf_counter()
            else:
                self.ready_at = started + 1 / self.max_fps
            return len(payload)
