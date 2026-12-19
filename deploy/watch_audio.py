"""Out-of-process snapshots. No audio samples, levels or client information."""
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
from statistics import median
import subprocess
import threading
import time

folder = Path.home()/".local/state/flow8"
folder.mkdir(parents=True, exist_ok=True)
log = logging.getLogger("overnight")
log.setLevel(logging.INFO)
log.addHandler(RotatingFileHandler(folder/"audio.jsonl", maxBytes=16*1024*1024,
                                   backupCount=7, encoding="utf8"))
source = Path(os.environ["XDG_RUNTIME_DIR"])/"flow8-aes67/status.json"
playback_status = Path("/proc/asound/F8/pcm0p/sub0/status")
igpu = Path("/sys/bus/pci/devices/0000:00:02.0/power")


def playback_sample(pid):
    # Read all three counters in a single ALSA status snapshot. The UI's
    # usb_out_ms sample is asynchronous and must not enter this subtraction.
    try:
        fields = dict(re.findall(r"^([a-z_]+)\s*:\s*(\S+)", playback_status.read_text(), re.M))
        if fields["state"] != "RUNNING" or int(fields["owner_pid"]) != pid:
            return None
        queued = int(fields["appl_ptr"]) - int(fields["hw_ptr"])
        delay = int(fields["delay"])
        if not 0 <= queued <= delay:
            return None
        return fields["trigger_time"], delay, queued, delay-queued
    except (OSError, KeyError, ValueError):
        return None


def journal():
    # Keep actual errors even when a worker exits between two snapshots.
    pattern = re.compile(r"ALSA|panicked|Broken pipe|underrun|xrun|clock jump|clock updates stopped|"
                         r"GUARD:|PTP_CLOCK|CPU affinity|grandmaster unknown|clock receive error|"
                         r"PTPv1|NATIVE previous|USB|dropout|tx lag|receive error|send returned error|"
                         r"Failed|Stopped|Started|原生|失锁|中断|退出", re.I)
    while True:
        with subprocess.Popen(["journalctl","--user","-u","flow8-audio","-n","0","-f","-o","cat"],
                              stdout=subprocess.PIPE,text=True,errors="replace") as proc:
            for line in proc.stdout:
                if pattern.search(line):
                    text = re.sub(r"\x1b\[[0-9;]*m","",line.strip())[:512]
                    entry = dict(time=time.strftime("%Y-%m-%dT%H:%M:%S%z"), journal=text)
                    if text.startswith("USB_PCM "):
                        entry["usb_pcm"] = {k:int(v) if v.lstrip("-").isdigit() else v
                                            for k,v in re.findall(r"(\w+)=(\S+)", text)}
                    log.info(json.dumps(entry,ensure_ascii=False))
        time.sleep(5)


threading.Thread(target=journal,daemon=True).start()
events = "state ptp worker_pid native_restarts late_blocks rx_gap_blocks tx_short_packets rx_late_packets usb_recoveries".split()
events += "clock_mode clock_holds clock_slews capture_recoveries".split()
metrics = "mode engine native_frames rx_packets rx_wait_blocks rx_avg_ms rx_p99_ms rx_peak_ms usb_in_ms usb_out_ms tx_min_ready tx_max_fpp rate_ppm".split()
metrics += "ptp_offset_ns clock_age_ms clock_max_age_ms clock_error_ns clock_peak_ns clock_rate_ppm".split()


def snapshot():
    try:
        data = json.loads(source.read_bytes())
        audio = data["aes67"]
        row = {key: audio.get(key) for key in events+metrics}
        row["capture"] = data["capture"]
        row["age_s"] = round(time.time()-data["ts"], 2)
        if row["age_s"] > 2:
            row["state"] = "stale"
        if row["state"] != "running":
            row["reason"] = audio.get("message", "")[:200]
        return row
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {"state":"unavailable","reason":type(exc).__name__}


last = {}
due = 0
last_change = 0
last_packet = None
last_sched = None
previous_wait = None
playback_epoch = None
playback_rows = []
fast_until = 0
while True:
    now = time.monotonic()
    row = snapshot()
    # /proc/PID/schedstat measures only the main PCM thread here. The wait
    # delta is cumulative runnable time, not a single stall or a dropout length.
    pid = row.get("worker_pid")
    sample = playback_sample(pid) if pid and row.get("state") == "running" and row.get("mode") == "inferno-return" else None
    new_trigger = False
    if sample:
        epoch = (pid, sample[0])
        if epoch != playback_epoch:
            playback_epoch = epoch
            playback_rows.clear()
            new_trigger = True
            fast_until = now+120
        playback_rows.append(sample[1:])
    elif not playback_epoch or playback_epoch[0] != pid or row.get("state") != "running":
        playback_epoch = None
        playback_rows.clear()
    try:
        if type(pid) is not int or pid <= 0 or row.get("state") != "running":
            raise ValueError
        run, wait, switches = map(int, Path(f"/proc/{pid}/schedstat").read_text().split()[:3])
        if last_sched and pid == last_sched[0] and wait >= last_sched[3]:
            row.update(sample_ms=round(1000*(now-last_sched[1]),2),
                       pcm_cpu_us=(run-last_sched[2])//1000,
                       pcm_wait_us=(wait-last_sched[3])//1000,
                       pcm_prev_wait_us=previous_wait,
                       pcm_switches=switches-last_sched[4])
        previous_wait = row.get("pcm_wait_us")
        last_sched = pid, now, run, wait, switches
    except (OSError, ValueError):
        last_sched = previous_wait = None
    if row.get("rx_packets") != last_packet:
        last_change, last_packet = now, row.get("rx_packets")
    row["rx_idle"] = bool(last_packet and now-last_change > 3)
    changed = [k for k in events+["capture","rx_idle","reason"] if row.get(k)!=last.get(k)]
    if new_trigger or changed or now >= due:
        row.update(time=time.strftime("%Y-%m-%dT%H:%M:%S%z"), mono_ms=round(now*1000), changed=changed,
                   load1=os.getloadavg()[0])
        if sample and playback_rows:
            delay, queued, extra = zip(*playback_rows)
            row.update(play_trigger=sample[0], play_samples=len(delay),
                       play_delay_frames=median(delay), play_queue_frames=median(queued),
                       play_driver_frames=median(extra), play_max_frames=max(delay))
        playback_rows.clear()
        try:
            row.update(igpu_control=(igpu/"control").read_text().strip(),
                       igpu_status=(igpu/"runtime_status").read_text().strip(),
                       igpu_suspended_ms=int((igpu/"runtime_suspended_time").read_text()))
        except (OSError, ValueError):
            pass
        for name in ("speed","carrier_changes"):
            try:
                row["nic_"+name] = int((Path("/sys/class/net/eno1")/name).read_text())
            except (OSError, ValueError):
                pass
        for name in ("rx_errors","rx_dropped","rx_missed_errors","tx_errors","tx_dropped"):
            try:
                row["nic_"+name] = int((Path("/sys/class/net/eno1/statistics")/name).read_text())
            except (OSError, ValueError):
                pass
        if last and last.get("worker_pid") != row.get("worker_pid"):
            row["previous"] = {k:last.get(k) for k in events+metrics}
        log.info(json.dumps(row,ensure_ascii=False,separators=(",",":")))
        last, due = row, now+(1 if (sample and now < fast_until) or row.get("clock_mode") in ("holdover","slewing") else 10)
    time.sleep(.25)
