#!/usr/bin/env python3
"""Supervise one private PipeWire server and its PTP-gated AES67 client."""

import argparse
from array import array
from contextlib import ExitStack
from ipaddress import IPv4Address, IPv4Network
import json
import math
import os
from pathlib import Path
import re
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time

if __package__:
    from . import pipewire_graph as pw
else:
    import pipewire_graph as pw

METERS = [{"name": pw.METER, "channels": 10, "offset": 0}]
BLOCK = 48000 // 20 * 10 * 4
ERRORS = (OSError, RuntimeError, ValueError, subprocess.SubprocessError)


def arguments(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["plan", "meters", "check", "run", "loopback", "network-test",
                                    "inferno", "inferno-return"],
                   help="loopback tests RTP/SAP on lo without PTP; run requires PTP")
    p.add_argument("--card", default=os.getenv("FLOW8_CARD", "hw:1,0"))
    p.add_argument("--iface", help="Dante Primary NIC")
    p.add_argument("--ip", help="IPv4 address of this NIC (required if it has multiple addresses)")
    p.add_argument("--clock", choices=["phc", "software"], default="phc")
    p.add_argument("--group", default="239.69.8.1", help="USB 1-8 multicast IP")
    p.add_argument("--native",action="store_true",help="opt-in native Inferno test bridge, FLOW 8 only")
    p.add_argument("--extra", help="Optional USB 9-10 multicast IP, e.g. 239.69.8.2")
    a = p.parse_args(argv)
    if a.native and (not a.mode.startswith("inferno") or a.card!="hw:F8,0"):
        p.error("--native requires inferno or inferno-return with --card hw:F8,0")
    if a.mode == "network-test":
        a.clock = "software"
    if a.mode == "loopback":
        if a.iface or a.ip:
            p.error("loopback always uses lo")
        a.iface, a.clock = "lo", "software"
    if not re.fullmatch(r"hw:[A-Za-z0-9_-]+,\d+", a.card):
        p.error("--card must be hw:CARD,DEVICE")
    if a.mode != "meters" and (not a.iface or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,14}", a.iface)):
        p.error("specify --iface for the Dante Primary network")
    if a.mode == "plan" and not a.ip:
        p.error("plan requires --ip")
    try:
        if a.ip:
            ip = IPv4Address(a.ip)
            if ip.is_multicast or ip.is_unspecified or ip.is_loopback or ip.is_reserved:
                p.error("invalid source address")
        for group in [a.group] + ([a.extra] if a.extra is not None else []):
            if IPv4Address(group) not in IPv4Network("239.69.0.0/16"):
                p.error("use 239.69.x.x multicast groups")
    except ValueError as exc:
        p.error(str(exc))
    if a.extra == a.group:
        p.error("multicast groups must differ")
    a.streams = [{"name": "FLOW8-1-8", "address": a.group, "port": 5004, "channels": 8, "offset": 0}]
    if a.extra:
        a.streams.append({"name": "FLOW8-9-10", "address": a.extra, "port": 5004, "channels": 2, "offset": 8})
    if a.mode.startswith("inferno"):
        if a.iface != "eno1" or a.extra or a.group != "239.69.8.1":
            p.error("Inferno 仅支持板载音频网口 eno1，不使用 AES67 组播参数")
        a.clock = "virtual"
        a.streams = []
    if a.mode == "meters":
        a.streams = []
    return a


def read(*cmd, timeout=2):
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, timeout=timeout)
    if proc.returncode:
        raise RuntimeError(f"{cmd[0]} 失败 {proc.stderr.strip()[:200]}")
    return proc.stdout


class DeviceLost(RuntimeError):
    """The USB capture device vanished, or its stream stopped delivering audio."""


def capture_state(card, root=Path("/")):
    """Report whether the capture device exists and its stream is running.

    PipeWire keeps a dead ALSA handle after a USB re-enumeration and keeps
    feeding silence, so data flow alone never reveals the loss.
    """
    match = re.fullmatch(r"hw:([A-Za-z0-9_-]+),(\d+)", card)
    if not match:
        return False, False, "声卡名称无效"
    try:
        cards = (root / "proc/asound/cards").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False, False, "无法读取声卡列表"
    index = None
    for line in cards.splitlines():
        found = re.match(r"\s*(\d+)\s+\[([^\]]+)\]", line)
        if found and found.group(2).strip() == match.group(1):
            index = int(found.group(1))
            break
    if index is None:
        return False, False, "未找到 USB 声卡"
    if not (root / f"dev/snd/pcmC{index}D{match.group(2)}c").exists():
        return False, False, "采集设备节点不存在"
    try:
        text = (root / f"proc/asound/card{index}/stream0").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True, True, ""
    section = text.split("Capture:", 1)
    if len(section) < 2:
        return True, True, ""
    status = re.search(r"Status:\s*(\S+)", section[1])
    running = bool(status and status.group(1) == "Running")
    return True, running, "" if running else "采集流已停止"


def wait_for_device(card, status):
    while True:
        present, _, reason = capture_state(card)
        if present:
            return
        status.update("waiting", f"USB 音频设备已断开（{reason}），等待重新连接", ptp="UNKNOWN")
        status.write(None)
        time.sleep(.2)


def preflight(a, *, check_network=True):
    programs = ["pipewire", "pw-link", "pw-cat", "pw-dump"]
    if a.mode not in ("meters", "loopback"):
        programs += ["ip", "pw-cli" if a.mode.startswith("inferno") else "pmc"]
        if a.clock == "phc":
            programs.append("ethtool")
    issues = []
    missing = [name for name in programs if not shutil.which(name)]
    if missing:
        issues.append("缺少命令 " + ", ".join(missing))
    if "pipewire" not in missing:
        versions = re.findall(r"libpipewire (\d+)\.(\d+)", read("pipewire", "--version"))
        if not versions or min((int(x), int(y)) for x, y in versions) < (1, 6):
            issues.append("需要 PipeWire 1.6 或以上版本及匹配的工具和模块")
    if issues:
        raise RuntimeError("，".join(issues))
    if a.mode == "meters" or a.mode.startswith("inferno"):
        return
    if a.mode == "loopback":
        a.ip = "127.0.0.1"
        return
    if check_network:
        check_interface(a)


def check_interface(a):
    net = json.loads(read("ip", "-j", "-4", "addr", "show", "dev", a.iface))
    if not net or not {"UP", "MULTICAST", "LOWER_UP"} <= set(net[0]["flags"]):
        raise RuntimeError("检查音频网口链路、组播能力和 IPv4 地址")
    addresses = [i["local"] for i in net[0]["addr_info"] if i["family"] == "inet"]
    if not a.ip and len(addresses) == 1:
        a.ip = addresses[0]
    if not a.ip or a.ip not in addresses:
        raise RuntimeError(f"用 --ip 选择 {a.iface} 的一个 IPv4 地址 {addresses}")
    for target in [pw.SAP_IP] + [s["address"] for s in a.streams]:
        routes = json.loads(read("ip", "-j", "route", "get", target, "from", a.ip))
        if not routes or routes[0].get("dev") != a.iface:
            raise RuntimeError(f"{target} 的组播路由不走 {a.iface}，请先核对音频网路由")
    if a.clock == "phc":
        capabilities = read("ethtool", "-T", a.iface)
        m = re.search(r"PTP Hardware Clock:\s*(\d+)", capabilities)
        if not m or not all(t in capabilities for t in ("hardware-transmit", "hardware-receive")):
            raise RuntimeError(f"{a.iface} 未报告可用的 PHC 和硬件收发时间戳")
        a.phc = "/dev/ptp" + m[1]
        if not os.access(a.phc, os.R_OK):
            raise RuntimeError(f"当前用户无法读取 /dev/ptp{m[1]}")


def network_wait(a, requested_ip):
    # Only the RTP sender depends on ethernet. A missing cable must not
    # prevent the USB meters from running or cause fallback to another NIC.
    a.ip = requested_ip
    try:
        check_interface(a)
    except ERRORS as exc:
        a.ip = None
        return f"USB 电平正常 · 等待 {a.iface}，{str(exc)[:130]}"
    return ""


def parse_clock(text, iface, clock):
    props = dict(re.findall(r"^\s*(\w+)[ \t]+(\S+)", text, re.M))
    mode = "HARDWARE" if clock == "phc" else "SOFTWARE"
    if props.get("interface") != iface or props.get("timestamping") != mode:
        return "UNKNOWN", f"核对 ptp4l 的网口 {iface}、时间戳模式 {mode} 和只读套接字"
    state = props.get("portState", "UNKNOWN")
    if state != "SLAVE" or props.get("gmPresent") != "true":
        return state, "等待上游 PTPv2 主时钟"
    return state, ""


def clock_status(a, directory):
    try:
        data = read("pmc", "-u", "-s", pw.PTP_SOCKET, "-i", str(directory / "pmc"),
                    "-b", "0", "-d", "0", "GET PORT_PROPERTIES_NP", "GET TIME_STATUS_NP",
                    timeout=1.5)
    except ERRORS as exc:
        return "UNKNOWN", str(exc)
    return parse_clock(data, a.iface, a.clock)


def silence():
    return [dict(peak=0, db=-90.0, hold=-90.0, clip=0) for _ in range(10)]


def levels(block, previous):
    samples = array("i", block)
    result = []
    for channel, old in enumerate(previous):
        lane = samples[channel::len(previous)]
        peak = max(max(lane), -min(lane))
        db = max(-90.0, round(20 * math.log10(max(peak, 1) / 2**31), 1))
        result.append(dict(peak=peak, db=db, clip=old["clip"] + (peak >= 0x7fffff00),
                           hold=max(db, old["hold"] - 1.5)))
    return result


class Status:
    def __init__(self, a, directory):
        self.path = directory / "status.json"
        self.last = 0
        self.aes67 = dict(mode=a.mode, iface=a.iface or "", ip=a.ip or "", clock=a.clock,
                          ptp="UNKNOWN", quantum=pw.QUANTUM,
                          streams=a.streams, state="waiting", message="准备 USB 采集")
        self.write(None)

    def update(self, state, msg, **kwargs):
        if (state, msg) != (self.aes67["state"], self.aes67["message"]):
            print(state, msg, flush=True)
        self.aes67 = dict(self.aes67, state=state, message=msg, **kwargs)

    def write(self, meters):
        bridge = self.aes67
        if bridge.get("state")=="running" and getattr(self,"returns",None):
            bridge = dict(bridge,rx_meters=self.returns.meters)
        data = dict(ts=time.time(), capture="run" if meters else "stop",
                    meters=meters or silence(), xruns=None, aes67=bridge)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def meter_loop(self, pipe):
        meters = silence()
        while True:
            block = pipe.read(BLOCK)
            if len(block) != BLOCK:
                return
            meters = levels(block, meters)
            self.write(meters)
            self.last = time.monotonic()


def matches_sap(data, stream, synced=True):
    # Only accept SAPv1 IPv4 session announcements without encryption or compression.
    if len(data) < 8 or data[0] != 0x20:
        return False
    msg = data[8 + data[1] * 4:]
    if not msg.startswith(b"application/sdp\x00"):
        return False
    sdp = msg.split(b"\x00", 1)[1].decode("ascii", errors="replace").replace("\r", "")
    media = re.search(r"^m=audio 5004 RTP/AVP (\d+)$", sdp, re.M)
    return bool(media
                and f"s={stream['name']}\n" in sdp
                and re.search(r"^c=IN IP4 " + re.escape(stream["address"]) + r"(?:/\d+)?$", sdp, re.M)
                and f"a=rtpmap:{media[1]} L24/48000/{stream['channels']}\n" in sdp
                and re.search(r"^a=ptime:1(?:\.0+)?$", sdp, re.M)
                and ("a=ts-refclk:ptp=" in sdp if synced else "a=ts-refclk:local\n" in sdp)
                and "a=mediaclk:direct=0" in sdp)


class Probe:
    """Observe actual local multicast loopback, separate from real-time audio."""

    def __init__(self, streams, ip, synced=True):
        self.streams, self.ip = streams, ip
        self.synced = synced
        self.counters = {s["name"]: dict(packets=0, gaps=0, jumps=0, sap=0) for s in streams}
        self.sockets, self.last, self.sap, self.rtp = {}, {}, {}, {}
        self.done = threading.Event()

    def start(self, stack):
        for stream in [*self.streams, {"address": pw.SAP_IP, "port": pw.SAP_PORT}]:
            sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((stream["address"], stream["port"]))
            membership = socket.inet_aton(stream["address"]) + socket.inet_aton(self.ip)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, membership)
            self.sockets[sock] = stream
        thread = threading.Thread(target=self.listen, daemon=True)
        thread.start()
        stack.callback(thread.join, 1)
        stack.callback(self.done.set)

    def listen(self):
        while not self.done.is_set():
            for sock in select.select(list(self.sockets), [], [], .2)[0]:
                data, origin = sock.recvfrom(4096)
                if origin[0] == self.ip:
                    self.receive(self.sockets[sock], data, time.monotonic())

    def receive(self, stream, data, now):
        if stream["port"] == pw.SAP_PORT:
            for s in self.streams:
                if matches_sap(data, s, self.synced):
                    self.sap[s["name"]] = now
                    self.counters[s["name"]]["sap"] += 1
        elif len(data) == 12 + 48 * stream["channels"] * 3 and data[0] == 0x80:
            name = stream["name"]
            seq, stamp, source = struct.unpack_from("!HII", data, 2)
            prior = self.last.get(name)
            stats = self.counters[name]
            stats["packets"] += 1
            if prior:
                stats["gaps"] += (seq-prior[0]) % 65536 != 1 or prior[2] != source
                stats["jumps"] += (stamp-prior[1]) % 2**32 != 48
            if prior == ((seq - 1) % 65536, (stamp - 48) % 2**32, source):
                self.rtp[name] = now
            self.last[name] = seq, stamp, source

    def waiting(self, now):
        for stream in self.streams:
            name = stream["name"]
            if now - self.rtp.get(name, -math.inf) > 1:
                return "等候 1 ms RTP 回环 " + name
            if now - self.sap.get(name, -math.inf) > 30:
                return "等候 SAP/SDP 公告 " + name
        return ""


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def process(stack, cmd, **kwargs):
    proc = subprocess.Popen(cmd, **kwargs)
    stack.callback(stop, proc)
    return proc


def start_pw(stack, directory, config, name):
    path = directory / f"{name}.conf"
    path.write_text(config, encoding="utf-8")
    return process(stack, ["pipewire", "-c", str(path)])


def graph():
    return json.loads(read("pw-dump"))


def wait_for(proc, operation):
    deadline = time.monotonic() + 5
    while True:
        if proc.poll() is not None:
            raise RuntimeError(f"{proc.args[0]} 已退出，检查控制台日志和设备占用")
        try:
            return operation(graph())
        except ERRORS:
            if time.monotonic() >= deadline:
                raise
            time.sleep(.1)


def connect(proc, targets):
    for output, inp in wait_for(proc, lambda g: pw.patch(g, targets)):
        read("pw-link", str(output), str(inp))
    wait_for(proc, lambda g: pw.verify(g, targets))


def supervise(a, directory, status):
    # Each caller inherits an isolated server socket, not the desktop graph.
    os.environ.update(PIPEWIRE_RUNTIME_DIR=str(directory), PIPEWIRE_REMOTE=pw.SERVER)
    with ExitStack() as stack:
        server = start_pw(stack, directory, pw.server_config(a.card), "server")
        wait_for(server, lambda g: pw.ports(g, pw.INPUT, "out", 10))
        meter = subprocess.Popen(pw.meter_command(), stdout=subprocess.PIPE)
        reader = threading.Thread(target=status.meter_loop, args=(meter.stdout,), daemon=True)
        # Pipe must be closed by stopping pw-cat before the thread is joined.
        stack.callback(meter.stdout.close)
        stack.callback(reader.join, 2)
        stack.callback(stop, meter)
        reader.start()
        connect(meter, METERS)
        time.sleep(.25)
        status.last = time.monotonic()
        tx = stack.enter_context(ExitStack())
        sender = None
        locked = 0
        stalled = None
        requested_ip = a.ip
        while True:
            if time.monotonic() - status.last > 1 or not reader.is_alive():
                raise RuntimeError("USB 采集或电平数据中断")
            present, running, reason = capture_state(a.card)
            if not present:
                raise DeviceLost(reason)
            if running:
                stalled = None
            elif stalled is None:
                stalled = time.monotonic()
            elif time.monotonic() - stalled > 1.5:
                raise DeviceLost(reason)
            current = graph()
            pw.verify(current, METERS)
            if a.mode == "meters":
                status.update("stopped", "仅采集 USB 电平")
            else:
                local = a.mode == "loopback"
                test = local or a.mode == "network-test"
                previous_ip = a.ip
                reason = "" if local else network_wait(a, requested_ip)
                if not reason and sender and previous_ip != a.ip:
                    reason = "音频网口地址变化，正在重新检查发送配置"
                if reason:
                    ptp = "UNKNOWN"
                else:
                    ptp, reason = ("LOCAL", "") if test else clock_status(a, directory)
                if reason:
                    locked = 0
                    status.update("waiting", reason, ptp=ptp, ip=a.ip or "", counters={})
                    tx.close()
                    sender = None
                else:
                    locked += 1
                    if locked < 3:
                        status.update("waiting", "准备 RTP 测试" if test else "确认 PTP 连续锁定", ptp=ptp, ip=a.ip)
                    elif not sender:
                        status.update("waiting", "连接发送通道", ptp=ptp)
                        probe = Probe(a.streams, a.ip, not test)
                        probe.start(tx)
                        sender = start_pw(tx, directory,
                                          pw.sender_config(a.iface, a.ip, a.clock, a.streams, synced=not test), "sender")
                        connect(sender, a.streams)
                        # A failed clock.interface lookup can leave a working
                        # driver on the default clock. Check the actual open FD.
                        if a.clock == "phc" and not any(
                            str(fd.resolve()) == a.phc
                            for fd in Path(f"/proc/{sender.pid}/fd").iterdir()
                        ):
                            raise RuntimeError(f"PipeWire 未打开网卡时钟 {a.phc}")
                        start = time.monotonic()
                    else:
                        pw.verify(current, a.streams)
                        now = time.monotonic()
                        reason = probe.waiting(now)
                        if reason and now - start > 35:
                            raise RuntimeError(reason + " 超时，检查网口、路由及 PipeWire 模块")
                        result = "testing" if test else "sending"
                        detail = ("仅本机回环 · 已验证 RTP 与 SAP，未同步 PTP，未向局域网发送" if local
                                  else "有线网正在发送真实音频，参考时钟为本机，尚未同步 PTP" if test
                                  else "本机已观测到 RTP 和 SAP，DM3 订阅待接收端确认")
                        status.update("waiting" if reason else result, reason or detail, ptp=ptp,
                                      counters={k: v.copy() for k,v in probe.counters.items()})
            time.sleep(.8)


def main():
    a = arguments()
    if a.mode == "plan":
        print(pw.server_config(a.card))
        print(pw.sender_config(a.iface, a.ip, a.clock, a.streams))
        return 0
    if sys.platform != "linux" or sys.byteorder != "little":
        sys.exit("运行桥接需要小端 Linux")
    import fcntl

    base = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    directory = base / "flow8-aes67"
    directory.mkdir(mode=0o700, exist_ok=True)
    if not directory.is_absolute() or directory.is_symlink() or directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077:
        sys.exit(f"需要当前用户专属目录 {directory}，权限 0700")
    lock = (directory / "lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("桥接实例已在运行")
    os.environ["LC_ALL"] = "C"
    if a.mode == "check":
        preflight(a)
        ptp, reason = clock_status(a, directory)
        print(a.iface, a.ip, a.clock, ptp, reason or "PTP 已锁定，未打开 USB 或发送音频")
        return int(bool(reason))
    status = Status(a, directory)
    print(f"FLOW8_BRIDGE_STATUS={status.path}", flush=True)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    failures = 0
    requested_ip = a.ip
    try:
        while True:
            try:
                wait_for_device(a.card, status)
                a.ip = requested_ip
                preflight(a, check_network=False)
                status.aes67["ip"] = a.ip or ""
                if a.mode.startswith("inferno"):
                    if __package__:
                        from . import inferno
                    else:
                        import inferno
                    inferno.supervise(a, directory, status)
                else:
                    supervise(a, directory, status)
            except DeviceLost as exc:
                failures = 0
                status.update("waiting", f"{exc}，正在重建音频图", ptp="UNKNOWN")
                status.write(None)
            except ERRORS as exc:
                # A freshly enumerated card is briefly unresolvable or busy.
                # Retry here instead of waiting for the service manager.
                failures += 1
                if failures > 8:
                    status.update("error", str(exc)[:250], ptp="UNKNOWN")
                    return 1
                status.update("waiting", f"音频图启动失败（{failures}/8）· {str(exc)[:120]}", ptp="UNKNOWN")
                status.write(None)
                time.sleep(.5)
    except KeyboardInterrupt:
        status.update("stopped", "已停止", ptp="UNKNOWN")
    except ERRORS as exc:
        status.update("error", str(exc)[:250], ptp="UNKNOWN")
        return 1
    finally:
        status.write(None)
    return 0


if __name__ == "__main__":
    # The optional Inferno module shares this instance including DeviceLost.
    sys.modules.setdefault("aes67", sys.modules[__name__])
    try:
        sys.exit(main())
    except ERRORS as exc:
        sys.exit(str(exc))
