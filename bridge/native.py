"""Supervisor for the opt-in native Inferno candidate. Only control and meters pass through Python."""
import json
import math
import os
from pathlib import Path
import selectors
import subprocess
import time

if __package__:
    from . import aes67 as audio, dante_patch, clock_filter
else:
    import aes67 as audio, dante_patch, clock_filter

ENGINE = Path.home()/ "flow8-build/inferno/native-candidate"


def separate_workers(pid):
    # The native worker drops RR on the control/runtime and telemetry threads.
    # Move only those back to the supervisor CPUs after startup.
    if not os.getenv("FLOW8_RT_CPUS"):
        return
    background = os.sched_getaffinity(0)
    moved = []
    for task in (Path("/proc")/str(pid)/"task").iterdir():
        tid = int(task.name)
        try:
            if os.sched_getscheduler(tid)==os.SCHED_OTHER:
                os.sched_setaffinity(tid,background)
                moved.append(tid)
        except ProcessLookupError:
            continue
    print("CPU affinity",pid,"RR",sorted(os.sched_getaffinity(pid)),
          "background",sorted(background),"threads",moved,flush=True)


def rr_priority():
    priority = int(os.environ.get("FLOW8_AUDIO_RR", "6"))
    if not 1 <= priority <= 40:
        raise ValueError("原生音频 RR 优先级应在 1–40 之间")
    return priority


def encode(patch):
    dante_patch.validate(patch)
    values = patch["tx"] + patch["out"]
    return sum(value << (4*i) for i,value in enumerate(values)), (" ".join(map(str,values))+"\n").encode()


def rx_stats(count, total, peak, p99, late_packets, recovered):
    if min(count,total,peak,p99,late_packets,recovered)<0 or p99>4800:
        raise ValueError("原生延迟计数无效")
    return dict(rx_packets=count, rx_late_packets=late_packets,
                rx_avg_ms=round(total/count/48,3) if count else None,
                rx_peak_ms=round(peak/48,3) if count else None,
                rx_p99_ms=round(p99/48,3) if count else None,
                usb_recoveries=recovered)


def parse(line, previous):
    prefix, bracket, raw = line.partition(b"[")
    fields = list(map(int, prefix.split()))
    extra = {}
    if len(fields) == 33:
        seq,n,total,peak,p99,capture_recoveries = fields[27:]
        fields = fields[:27]
        if min(seq,n,total,peak,p99,capture_recoveries)<0 or p99>peak or peak>4800:
            raise ValueError("分时统计无效")
        extra.update(capture_recoveries=capture_recoveries,interval=dict(
            seq=seq,packets=n,avg=round(total/n/48,3) if n else None,
            peak=round(peak/48,3) if n else None,p99=round(p99/48,3) if n else None))
    if len(fields) == 27:
        token, count, total, peak, p99, late, gap, short, ready, recover = fields[17:]
        fields = fields[:17]
        if min(token,gap,short)<0 or not -1 <= ready <= 4096:
            raise ValueError("统计窗口无效")
        extra["stats_window"] = dict(rx_stats(count,total,peak,p99,late,recover),
            since_ms=token,rx_gap_blocks=gap,tx_short_packets=short,
            tx_min_ready=None if ready==-1 else ready)
    if len(fields) == 17:
        count, total, peak, p99, late_packets, recovered, capture, playback = fields[9:]
        fields = fields[:9]
        extra.update(rx_stats(count,total,peak,p99,late_packets,recovered),
                     usb_in_ms=round(capture/48,3) if capture>=0 else None,
                     usb_out_ms=round(playback/48,3) if playback>=0 else None)
    if len(fields) == 4:  # Previous native build, without RX counters
        fields.extend((None, None))
    if len(fields) == 6:  # Previous build without per-packet TX checks
        fields.extend((None, None, None))
    word, frames, late, ppm, waited, gaps, fpp, short, ready = fields
    if fpp is not None:
        if not 0 <= fpp <= 256 or short < 0 or not -1 <= ready <= 4096:
            raise ValueError("原生发送包统计无效")
        # No packet yet. A zero margin is a valid measurement.
        fpp = fpp or None
        ready = None if ready == -1 else ready
    if waited is not None and (waited < 0 or gaps < 0):
        raise ValueError("原生音频计数无效")
    values = json.loads(bracket + raw)
    if (not isinstance(values,list) or len(values)!=14 or
            any(type(x) is not int or x<0 or x>2**31 for x in values)):
        raise ValueError("原生音频电平数据无效")
    meters = []
    for x,old in zip(values,previous):
        db=max(-90.,round(20*math.log10(max(1,x)/2**31),1))
        meters.append(dict(peak=x,db=db,hold=max(db,old["hold"]-1.5),
                           clip=old["clip"]+int(x>=0x7fffff00)))
    return word,frames,late,ppm,waited,gaps,meters,dict(
        tx_max_fpp=fpp,tx_short_packets=short,tx_min_ready=ready,**extra)


def previous_run(audio_status):
    # The Python service survives worker failures and clock re-locks.
    # Keep the previous summary in the journal, without storing PCM or peaks.
    count = audio_status.get("native_restarts", 0)
    if audio_status.get("native_frames", 0):
        keys = ("native_frames", "late_blocks", "tx_short_packets", "tx_min_ready",
                "tx_max_fpp", "rx_wait_blocks", "rx_gap_blocks","rx_packets",
                "rx_late_packets","rx_peak_ms","usb_recoveries")
        print("NATIVE previous", {k: audio_status.get(k) for k in keys}, flush=True)
        count += 1
    return count


def reset_request(path, pid):
    try:
        worker, token = map(int, path.read_text().split())
        if worker == pid and 0 < token < 2**53:
            return token
    except (OSError, ValueError):
        pass
    return 0


def run(a,root,status,clock,stack,ip,ident,interface_ip):
    if not (a.iface=="eno1" and ip and a.card=="hw:F8,0" and a.mode in ("inferno","inferno-return")):
        raise ValueError("原生桥只支持 FLOW 8 和板载 eno1")
    if not os.access(ENGINE, os.X_OK):
        raise RuntimeError("尚未构建原生音频测试程序")
    mode = "--return" if a.mode=="inferno-return" else "--monitor"
    # Give the child a bounded priority, keep the file/clock supervisor at normal priority.
    # Fail closed if the service lacks permission to launch an RR worker.
    relay = clock_filter.Relay(root,stack)
    cmd = ["chrt","-r",str(rr_priority()),str(ENGINE),mode,ip,ident,str(relay.path)]
    if os.getenv("FLOW8_RT_CPUS"):
        cmd = ["taskset","-c",os.environ["FLOW8_RT_CPUS"]]+cmd
    proc = subprocess.Popen(cmd,
                            stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=4096,
                            env=dict(os.environ,MALLOC_ARENA_MAX='2',TMPDIR='/tmp'))
    stack.callback(proc.stdout.close)
    stack.callback(proc.stdin.close)
    stack.callback(audio.stop,proc)
    selector=stack.enter_context(selectors.DefaultSelector())
    selector.register(proc.stdout,selectors.EVENT_READ)
    patch=dante_patch.load()
    word,packet=encode(patch)
    proc.stdin.write(packet)
    proc.stdin.flush()
    meters=audio.silence()+audio.silence()[:4]
    restarts=previous_run(status.aes67)
    reset_sent=0
    restart_base=status.aes67.get("stats_restart_base",0)
    status.update("waiting","原生引擎启动中",engine="native",quantum=12,ip=ip,active_patch=None,
                  native_restarts=restarts,native_frames=0,stats_window=None,interval=None,
                  capture_recoveries=0)
    status.write(None)
    check=last_frames=0
    buffered=b""
    state="Slave"
    deadline=time.monotonic()+8
    while True:
        now=time.monotonic()
        if proc.poll() is not None:
            raise RuntimeError("原生收发进程退出，请核对实时调度权限、USB 和时钟日志")
        if now>=deadline:
            raise RuntimeError("原生 USB 音频停滞")
        if now>=check:
            # Startup still requires three locked observations. Once running,
            # the relay owns the 8 s holdover budget. The 3 s Rust watchdog
            # now detects only a stalled relay, not Statime's 5 s guard.
            _,state=clock.status()
            if interface_ip(a.iface,a.ip)!=ip:
                raise audio.DeviceLost("eno1 断开，原生收发已停止")
            timing=relay.update(proc.pid,clock.sample,state)
            if timing is None:
                raise audio.DeviceLost("PTPv1 时钟不可用，停止收发并重新锁定")
            timing.update(clock.metrics)
            state = {"holdover":"保持","slewing":"校正"}.get(timing["clock_mode"],state)
            updated=dante_patch.load()
            # Older workers treat any non-matrix command as EOF. Only send a
            # reset after seeing the extended report from this worker.
            if status.aes67.get("stats_window"):
                token=reset_request(root/"stats-reset",proc.pid)
                if token and token!=reset_sent:
                    proc.stdin.write(f"stats {token}\n".encode())
                    proc.stdin.flush()
                    reset_sent=token
            if updated!=patch:
                patch=updated
                word,packet=encode(patch)
                proc.stdin.write(packet)
                proc.stdin.flush()
            check=now+.2
        if not selector.select(.06):
            continue
        data=os.read(proc.stdout.fileno(),4096)
        if not data:
            raise RuntimeError("原生音频上报中断")
        *lines,buffered=(buffered+data).split(b"\n")
        if len(buffered)>1024:
            raise RuntimeError("原生音频上报格式错误")
        if not lines:
            continue
        actual,frames,late,ppm,waited,gaps,meters,tx=parse(lines[-1],meters)
        if frames<=last_frames:
            continue
        if not last_frames:
            separate_workers(proc.pid)
        last_frames=frames
        window=tx.get("stats_window")
        if window is not None:
            if window["since_ms"]:
                restart_base=restarts
            window["native_restarts"]=restarts-restart_base
        deadline=now+.6
        ack=actual==word
        status.update("running" if ack else "waiting",
                      "原生收发实验 · 请在接收端验证" if ack else "等待矩阵生效",
                      ptp=state,rx_meters=meters[10:],active_patch=patch if ack else None,
                      late_blocks=late,rate_ppm=ppm,rx_wait_blocks=waited,rx_gap_blocks=gaps,
                      native_frames=frames,worker_pid=proc.pid,stats_restart_base=restart_base,**tx,**timing)
        status.write(meters[:10])
