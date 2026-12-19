"""Per-interval Dante telemetry. Retained in the console even with no browsers."""
from collections import deque


COUNTERS = dict(late="rx_late_packets", gap="rx_gap_blocks", short="tx_short_packets",
                underrun="usb_recoveries", overrun="capture_recoveries", blocks="late_blocks")


class Trends:
    def __init__(self):
        self.rows = deque(maxlen=1000)
        self.worker = self.seq = None
        self.counters = {}
        self.samples = []
        self.reset = 0

    def observe(self, a, now):
        if self.rows and now < self.rows[-1]["t"]:
            self.rows.clear()
        while self.rows and now-self.rows[0]["t"] > 900000:
            self.rows.popleft()
        interval = a.get("interval")
        if not interval or a.get("state") != "running" or a.get("engine") != "native":
            self.samples.clear()
            if self.rows and self.rows[-1].get("online"):
                self.rows.append(dict(t=now, online=False))
            return
        pid = a["worker_pid"]
        changed = pid != self.worker
        if changed:
            self.samples.clear()
            self.counters = {}
        self.samples.append((a.get("usb_in_ms"),a.get("usb_out_ms")))
        if len(self.samples)>64:
            self.samples.pop(0)
        if not changed and interval["seq"] == self.seq:
            return
        reset = (a.get("stats_window") or {}).get("since_ms",0)
        row = dict(interval, t=now, online=True, restart=changed and self.worker is not None,
                   reset=bool(reset and reset!=self.reset), clock=a.get("clock_mode"))
        for i, key in enumerate(("input","output")):
            values = [x[i] for x in self.samples if x[i] is not None]
            row[key] = max(values,default=None)
        self.samples.clear()
        for key, name in COUNTERS.items():
            count = a.get(name) or 0
            row[key] = max(0,count-self.counters.get(key,0))
            self.counters[key] = count
        self.worker, self.seq, self.reset = pid, interval["seq"], reset
        self.rows.append(row)
