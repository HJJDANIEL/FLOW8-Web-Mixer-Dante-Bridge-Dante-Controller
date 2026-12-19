"""Summarize an overnight run, including resets and gaps in observation."""
import argparse
import json
from datetime import datetime
from pathlib import Path
import time


def records(folder, since):
    for suffix in [f".{i}" for i in range(7,0,-1)]+[""]:
        path = folder/("audio.jsonl"+suffix)
        if not path.exists() or path.stat().st_mtime < since:
            continue
        with path.open(encoding="utf8") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                    stamp = datetime.strptime(row["time"],"%Y-%m-%dT%H:%M:%S%z").timestamp()
                except (ValueError,KeyError):
                    continue
                if stamp >= since:
                    yield stamp,row


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hours",type=float,default=12)
    args = parser.parse_args()
    counters = ["rx_packets","rx_late_packets","rx_gap_blocks","late_blocks",
                "tx_short_packets","usb_recoveries","clock_holds","clock_slews","nic_rx_errors","nic_rx_dropped",
                "nic_rx_missed_errors","nic_tx_errors","nic_tx_dropped"]
    totals = dict.fromkeys(counters,0)
    previous = {}
    last_pid = last_stamp = None
    result = dict(worker_changes=0, observation_gaps=0, rx_idle_events=0, snapshots=0,
                  guard_warnings=0)
    alarms = []
    for stamp,row in records(Path.home()/".local/state/flow8",time.time()-3600*args.hours):
        if "journal" in row:
            if "GUARD: detected abrupt change" in row["journal"]:
                result["guard_warnings"]+=1
            alarms.append((row["time"],row["journal"]))
            continue
        result.setdefault("start",row["time"])
        result["end"] = row["time"]
        result["snapshots"] += 1
        for k in ("clock_peak_ns","clock_max_age_ms"):
            if row.get(k) is not None:
                result[k]=max(result.get(k,0),row[k])
        if row.get("ptp_offset_ns") is not None:
            result["max_abs_ptp_offset_ns"]=max(result.get("max_abs_ptp_offset_ns",0),
                                               abs(row["ptp_offset_ns"]))
        if last_stamp and stamp-last_stamp>15:
            result["observation_gaps"] += 1
        last_stamp = stamp
        pid = row.get("worker_pid")
        reset = pid and last_pid and pid!=last_pid
        if reset:
            result["worker_changes"]+=1
        if pid:
            last_pid = pid
        if row.get("rx_idle") and "rx_idle" in row["changed"]:
            result["rx_idle_events"]+=1
        for k in counters:
            v = row.get(k)
            if v is None:
                continue
            old = previous.get(k,v)
            totals[k] += v if (reset and not k.startswith("nic_")) or v<old else v-old
            previous[k]=v
        if row.get("rx_packets"):
            for k in ("rx_avg_ms","rx_p99_ms","rx_peak_ms"):
                result["last_worker_"+k]=row[k]
        if row.get("state")!="running" and "state" in row.get("changed",[]):
            alarms.append((row["time"],row["state"]))
    result["observed_increments"]=totals
    result["last_20_events"]=alarms[-20:]
    result["last_snapshot_age_s"]=round(time.time()-last_stamp) if last_stamp else None
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
