"""CPU-only temperature acquisition and time based thermal control."""
import json
import math
import os
from pathlib import Path
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Protocol

THERMAL_DEFAULTS = {
    "enabled": True, "fire_on_temp": 45.0, "fire_off_temp": 43.0,
    "fire_max_temp": 90.0, "poll_seconds": 1.0, "smoothing_seconds": 4.0,
    "fire_max_speed_multiplier": 1.8, "hold_seconds": 15.0,
    "fallback_temp": 42.0, "redetect_seconds": 10.0,
}


def clamp(value, low=0.0, high=1.0):
    return max(low, min(high, value))


@dataclass(frozen=True)
class TemperatureReading:
    celsius: float
    sensor: str
    identifier: str


class TemperatureProvider(Protocol):
    def read(self) -> TemperatureReading | None: ...
    def close(self): ...


def select_cpu_sensor(sensors):
    priority = {"cpu (tctl/tdie)": 0, "cpu package": 1, "core (tctl/tdie)": 2}
    valid = []
    for s in sensors:
        if not isinstance(s, dict):
            continue
        name = str(s.get("name", ""))
        value = s.get("value")
        if (s.get("hardware_type") == "Cpu" and s.get("sensor_type") == "Temperature"
                and name.casefold() in priority and type(value) in (float, int)
                and math.isfinite(value) and 0 < value <= 125):
            valid.append(s)
    if not valid:
        return None
    s = min(valid, key=lambda s: (priority[s["name"].casefold()], s.get("identifier", "")))
    return TemperatureReading(float(s["value"]), s["name"], s.get("identifier", ""))


class LibreHardwareMonitorProvider:
    """Local .NET helper, CPU sensors only; no WMI/ACPI or HWiNFO dependency.

    A blocked driver can only stall the child, which is killed/restarted on a
    deadline. Neither the renderer nor the temperature controller calls a DLL.
    """
    def __init__(self, directory=None, redetect_seconds=10):
        self.directory = Path(directory or Path(__file__).parent / "temperature")
        self.process = None
        self.reader = None
        self.lock = threading.Lock()
        self.latest = None
        self.received = 0.0
        self.started = 0.0
        self.retry_at = 0.0
        self.redetect_seconds = redetect_seconds
        self.error = ""

    def _start(self):
        exe = self.directory / "RGBMergeTemperature.exe"
        if not exe.exists():
            raise FileNotFoundError("Capteur local absent : lancer INSTALLER_TEMPERATURE.ps1")
        self.process = subprocess.Popen([str(exe)], cwd=self.directory, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.started = time.perf_counter()
        proc = self.process
        self.reader = threading.Thread(target=self._read_lines, args=(proc,), name="CPU helper reader", daemon=True)
        self.reader.start()

    def _read_lines(self, proc):
        try:
            for line in proc.stdout:
                try:
                    data = json.loads(line)
                    if isinstance(data, dict) and isinstance(data.get("sensors", []), list):
                        with self.lock:
                            if self.process is proc:
                                self.latest = data
                                self.received = time.perf_counter()
                except (ValueError, TypeError):
                    continue
        finally:
            proc.stdout.close()

    def read(self):
        now = time.perf_counter()
        if self.process is None:
            if now < self.retry_at:
                return None
            try:
                self._start()
            except (OSError, ValueError) as exc:
                self.error = str(exc)
                self.retry_at = now + self.redetect_seconds
                return None
        with self.lock:
            data, received = self.latest, self.received
        if self.process.poll() is not None or now - max(received, self.started) > 6:
            self.close()
            self.retry_at = now + self.redetect_seconds
            self.error = "Capteur CPU local perdu ; redétection programmée"
            return None
        if data is None or now - received > 3:
            return None
        self.error = data.get("error", "")
        return select_cpu_sensor(data.get("sensors", []))

    def close(self):
        self.retry_at = 0.0
        proc, self.process = self.process, None
        if proc is not None:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
        if self.reader is not None:
            self.reader.join(timeout=2)
            self.reader = None
        with self.lock:
            self.latest = None
            self.received = 0.0


@dataclass(frozen=True)
class ThermalState:
    temperature: float
    fire_active: bool
    heat: float
    speed_multiplier: float
    sensor: str
    status: str


class ThermalController:
    def __init__(self, config=None):
        self.config = {**THERMAL_DEFAULTS, **(config or {})}
        c = self.config
        if not c["fire_off_temp"] < c["fire_on_temp"] < c["fire_max_temp"]:
            raise ValueError("Thermal thresholds must be strictly increasing")
        self.filtered = float(c["fallback_temp"])
        self.last_update = None
        self.last_valid = None
        self.sensor = ""
        self.lock = threading.Lock()
        self.current = self.map_temperature(self.filtered, status="fallback")
        self.render_previous = self.filtered
        self.render_updated_at = None

    def resume(self, now):
        """Keep the filtered state while a fresh sensor starts after sleep."""
        self.last_update = now
        if self.last_valid is not None:
            self.last_valid = now
        with self.lock:
            self.render_previous = self.current.temperature
            self.render_updated_at = now

    def map_temperature(self, temp, status="valid", fire_active=None):
        c = self.config
        heat = clamp((temp - c["fire_on_temp"]) / (c["fire_max_temp"] - c["fire_on_temp"]))
        active = temp >= c["fire_on_temp"] if fire_active is None else fire_active
        return ThermalState(temp, active, heat,
                            1 + (c["fire_max_speed_multiplier"] - 1)*heat, self.sensor, status)

    def update(self, reading, now):
        before = self.render_snapshot(now).temperature
        dt = max(0.0, now - self.last_update) if self.last_update is not None else 0.0
        self.last_update = now
        valid = reading is not None and math.isfinite(reading.celsius) and 0 < reading.celsius <= 125
        alpha = 1 - math.exp(-dt / max(0.1, self.config["smoothing_seconds"]))
        if valid:
            self.filtered = (reading.celsius if self.last_valid is None else
                             self.filtered + alpha * (reading.celsius - self.filtered))
            self.last_valid = now
            self.sensor = f"{reading.sensor} [{reading.identifier}]"
            status = "valid"
        elif self.last_valid is not None and now - self.last_valid <= self.config["hold_seconds"]:
            status = "held"
        else:
            self.filtered += alpha * (self.config["fallback_temp"] - self.filtered)
            status = "fallback"
        active = self.current.fire_active
        if active and self.filtered <= self.config["fire_off_temp"]:
            active = False
        elif not active and self.filtered >= self.config["fire_on_temp"]:
            active = True
        state = self.map_temperature(self.filtered, status, active)
        with self.lock:
            self.render_previous = state.temperature if self.last_update is None or self.render_updated_at is None else before
            self.render_updated_at = now
            self.current = state
        return state

    def snapshot(self):
        with self.lock:
            return self.current

    def render_snapshot(self, now=None):
        """Interpolate between 1 Hz EMA samples; no per-second RGB stepping."""
        now = time.perf_counter() if now is None else now
        with self.lock:
            current = self.current
            if self.render_updated_at is None:
                return current
            x = clamp((now-self.render_updated_at) / max(0.25, self.config["poll_seconds"]))
            x = x*x*(3-2*x)
            temp = self.render_previous + (current.temperature-self.render_previous)*x
        # Only fire intensity is interpolated. ARCTIC/FEU switches immediately
        # when the 1 Hz filtered temperature crosses the hysteresis threshold.
        return self.map_temperature(temp, current.status, current.fire_active)
