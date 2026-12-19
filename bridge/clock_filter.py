"""Continuous media clock for the 48 kHz native bridge, outside the audio loop."""
import math
import socket
import struct
import time


WIRE = struct.Struct("=2sHHHqqqd")
RAW = getattr(time, "CLOCK_MONOTONIC_RAW", 4)
HOLD_NS = 8_000_000_000  # Statime may withhold updates for five seconds.
MAX_PHASE_NS = 3_000_000


def decode(data):
    if len(data) != WIRE.size:
        return None
    magic, major, _, flags, base, stamp, shift, rate = WIRE.unpack(data)
    if (magic != b"VC" or major != 1 or not flags & 1 or base != RAW
            or not math.isfinite(rate) or abs(rate) > .01):
        return None
    return stamp, shift, rate


def offset(clock, now):
    stamp, shift, rate = clock
    return shift + round((now-stamp)*rate)


def clamp(x, bound):
    return min(bound, max(-bound, x))


class Discipline:
    """Anchor every rate change at the old clock's current time, never step it."""
    def __init__(self):
        self.out = None
        self.mode = "acquiring"
        self.last = None
        self.error = None
        self.holds = self.corrections = self.max_error = self.max_age = 0
        self.base_rate = 0.

    def advance(self, now, sample, slave):
        fresh = (slave and sample is not None and 0 <= now-sample[0] < 1_000_000_000
                 and (self.last is None or sample[0] > self.last))
        if self.out is None:
            if not fresh:
                return None
            self.last = sample[0]
            self.base_rate = clamp(sample[2], 200e-6)
            self.out = (now, offset(sample, now), self.base_rate)
        previous = self.out
        phase = offset(previous, now)
        age = now-self.last
        self.max_age = max(self.max_age, age)
        if age >= HOLD_NS:
            self.mode = "expired"
            return None
        if fresh:
            self.error = offset(sample, now)-phase
            self.max_error = max(self.max_error, abs(self.error))
            if abs(self.error) <= MAX_PHASE_NS:
                self.last = sample[0]
                self.base_rate += clamp(clamp(sample[2],200e-6)-self.base_rate, 4e-6)
            else:
                fresh = False
        age = now-self.last
        if not slave or age >= 1_000_000_000 or (
                self.error is not None and abs(self.error)>MAX_PHASE_NS):
            mode = "holdover"
        elif not fresh:
            mode = self.mode
        elif abs(self.error) > (20_000 if self.mode=="slewing" else 80_000):
            mode = "slewing"
        else:
            mode = "locked"
        if mode != self.mode:
            self.holds += int(mode=="holdover")
            self.corrections += int(mode=="slewing")
        self.mode = mode
        # During holdover abandon any *phase* correction. Extrapolate the
        # oscillator's learned frequency, not the rate of an unfinished slew.
        target = self.base_rate if mode=="holdover" else previous[2]
        if fresh:
            target = self.base_rate + clamp(self.error / 2_000_000_000, 120e-6)
        rate = previous[2] + clamp(target-previous[2], 25e-6)
        self.out = (now, phase, rate)
        return WIRE.pack(b"VC",1,0,1,RAW,*self.out)

    def metrics(self, now):
        return dict(clock_mode=self.mode, clock_age_ms=round((now-self.last)/1e6,1),
                    clock_max_age_ms=round(self.max_age/1e6,1),
                    clock_error_ns=self.error, clock_peak_ns=self.max_error,
                    clock_holds=self.holds, clock_slews=self.corrections,
                    clock_rate_ppm=round(self.out[2]*1e6,3))


class Relay:
    """One local subscriber, shared by Inferno TX, RX and the USB producer."""
    def __init__(self, root, stack):
        self.path = root/"inferno-continuous"
        self.path.unlink(missing_ok=True)
        stack.callback(self.path.unlink,missing_ok=True)
        self.sock = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM))
        self.sock.bind(str(self.path))
        self.sock.setblocking(False)
        self.client = None
        self.filter = Discipline()
        self.last_log = 0

    def update(self, pid, sample, state):
        for _ in range(8):
            try:
                _, addr = self.sock.recvfrom(1)
            except BlockingIOError:
                break
            if isinstance(addr,str) and addr.startswith(f"/tmp/usrvclock-client.{pid}."):
                self.client = addr
        now = time.clock_gettime_ns(RAW)
        before = self.filter.mode
        data = self.filter.advance(now,sample,state.lower()=="slave")
        if self.filter.out is None:
            return None
        stats = self.filter.metrics(now)
        if before!=self.filter.mode or (self.filter.mode!="locked" and now-self.last_log>=1e9):
            print("PTP_CLOCK",before,"->",self.filter.mode,stats,flush=True)
            self.last_log = now
        if data is None:
            return None
        if self.client:
            self.sock.sendto(data,self.client)
        return stats
