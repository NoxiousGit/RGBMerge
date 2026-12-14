"""Windows power notifications; callbacks only publish state, never perform I/O."""
from collections import deque
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import os
import threading
import time

PBT_APMSUSPEND = 0x04
PBT_APMRESUMESUSPEND = 0x07
PBT_APMRESUMEAUTOMATIC = 0x12


@dataclass(frozen=True)
class PowerSnapshot:
    generation: int = 0
    suspended: bool = False
    changed_at: float = 0.0
    ready_at: float = 0.0


class PowerState:
    def __init__(self, config=None):
        config = config or {}
        self.resume_delay = max(2.0, float(config.get('resume_delay_s', 3.0)))
        self.blackout_seconds = max(0, min(1.0, float(config.get('suspend_blackout_s', .4))))
        self.lock = threading.Lock()
        self.current = PowerSnapshot()
        self.resume_seen = False
        self.messages = deque(maxlen=32)

    def snapshot(self):
        with self.lock:
            return self.current

    def notify(self, kind, now=None, force=False):
        now = time.perf_counter() if now is None else now
        with self.lock:
            old = self.current
            if kind == PBT_APMSUSPEND:
                if old.suspended:
                    return False
                self.resume_seen = False
                self.current = PowerSnapshot(old.generation+1, True, now, 0)
                self.messages.append('Veille détectée')
            elif kind in (PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND):
                # Automatic resume is normally followed by an interactive
                # resume, possibly much later. Recover once for the sleep cycle.
                if not force and not old.suspended and self.resume_seen:
                    return False
                self.resume_seen = True
                self.current = PowerSnapshot(old.generation+1, False, now, now+self.resume_delay)
                self.messages.append('Réveil détecté' + (' (interruption horloge)' if force else ''))
            else:
                return False
            return True

    def drain_messages(self):
        with self.lock:
            messages = list(self.messages)
            self.messages.clear()
            return messages


class EffectClock:
    """One active animation time: sleep preserves phases and particle state."""
    def __init__(self, now):
        self.last = now
        self.generation = 0
        self.elapsed = 0.0

    def step(self, now, power):
        gap = max(0, now-self.last)
        dt = 0.0 if power.suspended or power.generation != self.generation else min(.2, gap)
        self.last, self.generation = now, power.generation
        self.elapsed += dt
        return self.elapsed, dt


class WindowsPowerMonitor:
    def __init__(self, power, stop, log):
        self.power, self.stop, self.log = power, stop, log
        self.handle = wintypes.HANDLE()
        self.callback = self.parameters = self.dll = None
        self.available = False

    def _notify(self, context, kind, setting):
        if not self.stop.is_set():
            self.power.notify(kind)
        return 0  # ERROR_SUCCESS; no hardware, file, Tk or wait in the callback.

    def register(self):
        if os.name != 'nt':
            return
        callback_type = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p,
                                          wintypes.ULONG, ctypes.c_void_p)
        class Parameters(ctypes.Structure):
            _fields_ = [('Callback', callback_type), ('Context', ctypes.c_void_p)]
        self.dll = ctypes.WinDLL('powrprof', use_last_error=True)
        self.dll.PowerRegisterSuspendResumeNotification.argtypes = [
            wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(wintypes.HANDLE)]
        self.dll.PowerRegisterSuspendResumeNotification.restype = wintypes.DWORD
        self.dll.PowerUnregisterSuspendResumeNotification.argtypes = [wintypes.HANDLE]
        self.dll.PowerUnregisterSuspendResumeNotification.restype = wintypes.DWORD
        self.callback = callback_type(self._notify)
        self.parameters = Parameters(self.callback, None)
        code = self.dll.PowerRegisterSuspendResumeNotification(2, ctypes.byref(self.parameters),
                                                               ctypes.byref(self.handle))
        if code:
            raise ctypes.WinError(code)
        self.available = True

    def close(self):
        if self.handle.value:
            code = self.dll.PowerUnregisterSuspendResumeNotification(self.handle)
            if code:
                raise ctypes.WinError(code)
            self.handle = wintypes.HANDLE()
        self.available = False
        # Keep callback/parameters alive through unregister, including any
        # callback already dispatched by Windows.

    def run(self):
        try:
            try:
                self.register()
                if self.available:
                    self.log('Notifications veille/réveil Windows actives')
            except (OSError, AttributeError) as exc:
                self.log(f'Notifications Windows indisponibles : {exc}; détection par interruption horloge')
            while not self.stop.is_set():
                for message in self.power.drain_messages():
                    self.log(message)
                self.stop.wait(.05)
        finally:
            self.close()
