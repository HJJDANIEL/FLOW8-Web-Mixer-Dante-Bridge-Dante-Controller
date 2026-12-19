"""Optional experimental Inferno duplex adapter. No clock leader or system clock writes."""
from contextlib import ExitStack
import hashlib
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import socket
import subprocess
import threading
import time

if __package__:
    from . import aes67 as audio, pipewire_graph as pw, dante_patch, clock_filter
else:
    import aes67 as audio, pipewire_graph as pw, dante_patch, clock_filter

PREFIX = Path.home() / ".local/flow8-inferno"
NAME = "FLOW8-Inferno"
TX, RX, RETURN, RX_METER = "inferno.tx", "inferno.rx", "flow8.playback", "inferno.meters"
MODES = ("inferno", "inferno-return")
Q = 256


def alsa_device(pcm, name, ident, address, clock, tx=10, rx=4, port=None):
    fields = dict(NAME=name, DEVICE_ID=ident, BIND_IP=str(IPv4Address(address)),
                  SAMPLE_RATE=48000, TX_CHANNELS=tx, RX_CHANNELS=rx, CLOCK_PATH=str(clock),
                  RX_LATENCY_NS=10000000, TX_LATENCY_NS=10000000)
    if port:
        fields.update(ALT_PORT=port, PROCESS_ID=port)
    options = "".join(f" {k} {json.dumps(str(v))}\n" for k,v in fields.items())
    return f"pcm.{pcm} {{\n type inferno\n{options}}}\n"


def alsa_env(directory, config):
    path = directory / "inferno.asoundrc"
    plugin = PREFIX / "lib/libasound_module_pcm_inferno.so"
    path.write_text('</usr/share/alsa/alsa.conf>\npcm_type.inferno { lib "' + str(plugin) + '" }\n' + config)
    os.environ.update(ALSA_CONFIG_PATH=str(path),
                      PIPEWIRE_RUNTIME_DIR=str(directory), PIPEWIRE_REMOTE=pw.SERVER,
                      TMPDIR=str(directory), RUST_LOG="warn", TOKIO_WORKER_THREADS="2")


def adapter(name, device, count, capture, card=999):
    network = card is not None
    return {
        "factory.name": "api.alsa.pcm." + ("source" if capture else "sink"),
        "media.class": "Audio/Source" if capture else "Audio/Sink",
        "api.alsa.path": device, "node.name": name, "object.linger": True,
        "api.alsa.period-size": Q, "api.alsa.period-num": 16 if network else 8,
        "api.alsa.use-chmap": False, "audio.format": "S32LE", "audio.channels": count,
        "audio.rate": 48000, "audio.position": pw.aux(count), "resample.disable": False,
        "adapter.auto-port-config": pw.PORTS, "node.always-process": True,
        "node.pause-on-idle": False, "node.suspend-on-idle": False, "session.suspend-timeout-seconds": 0,
        "priority.driver": (2900 if capture else 3000) if network else 900,
        **({"api.alsa.pcm.card": card, "api.alsa.headroom": 256, "clock.name": "clock.inferno." + device}
           if network else {}),
    }


def create(props):
    audio.read("pw-cli", "create-node", "adapter", json.dumps(props), timeout=10)


def pairs(graph, source, source_count, dest, count, mapping=None):
    out = pw.ports(graph, source, "out", source_count)
    inp = pw.ports(graph, dest, "in", count)
    if count > source_count:
        raise ValueError("输出声道不足")
    if mapping is None:
        return list(zip(out, inp))
    return [(out[n-1], target) for n, target in zip(mapping, inp) if n]


def routes(playback=False, patch=None):
    mapping = dante_patch.defaults() if patch is None else dante_patch.validate(patch)
    result = [(pw.INPUT, 10, TX, 10, mapping["tx"]), (RX, 4, RX_METER, 4)]
    if playback:
        result.append((RX, 4, RETURN, 4, mapping["out"]))
    return result


def verify(graph, links):
    active = {(obj["info"]["output-port-id"], obj["info"]["input-port-id"]) for obj in graph
              if obj["type"] == "PipeWire:Interface:Link" and obj["info"]["state"] == "active"}
    for link in links:
        expected = set(pairs(graph,*link))
        targets = set(pw.ports(graph,link[2],"in",link[3]))
        if expected != {(a,b) for a,b in active if b in targets}:
            raise RuntimeError(f"路由不匹配 {link[0]} → {link[2]}")
        if not expected:
            continue
        for name in link[0], link[2]:
            if pw.node(graph,name)["info"]["state"] != "running":
                raise RuntimeError(f"{name} 未运行")
    return True


def connect(server, links, previous=()):
    # Break changed connections first. Never mix the previous and next source.
    def resolve(graph):
        return ({pair for link in previous for pair in pairs(graph,*link)},
                {pair for link in links for pair in pairs(graph,*link)})
    old, new = audio.wait_for(server, resolve)
    for out, inp in sorted(old-new):
        audio.read("pw-link", "-d", str(out), str(inp))
    for out, inp in sorted(new-old):
        audio.read("pw-link", str(out), str(inp))
    audio.wait_for(server,lambda g:verify(g,links))


def client_cmd(name, channels, capture=True):
    props = {"node.name": name, "adapter.auto-port-config": pw.PORTS}
    return ["pw-cat", "--record" if capture else "--playback", "--raw", "--target=0",
            f"--latency={Q}", "--rate=48000", f"--channels={channels}", "--format=s32",
            "--channel-map="+",".join(pw.aux(channels)), "-P", json.dumps(props), "-"]


def clock_config(iface, root):
    return f"""loglevel = "warn"
sdo-id = 0
domain = 0
# This Statime branch compares our own priority even in slave-only mode.
priority1 = 251
slave-only = true
virtual-system-clock = true
virtual-system-clock-base = "monotonic_raw"
usrvclock-export = true
usrvclock-path = "{root}/inferno-clock"
[observability]
observation-path = "{root}/inferno-observe"
observation-permissions = 0o600
[[port]]
interface = "{iface}"
network-mode = "ipv4"
hardware-clock = "none"
protocol-version = "PTPv1"
"""


def observation(directory, metrics=None):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
        sock.settimeout(.4)
        sock.connect(str(directory / "inferno-observe"))
        with sock.makefile("rb") as f:
            obj = json.loads(f.read(65536))
    instance = obj["instance"]
    if metrics is not None:
        # Pinned Statime serializes Duration as I96F32 nanoseconds.
        value = instance.get("current_ds",{}).get("offset_from_master")
        metrics["ptp_offset_ns"] = round(value/(1<<32)) if isinstance(value,int) else None
    return instance["port_ds"][0]["port_state"]


def interface_ip(iface, requested):
    if iface != "eno1":
        raise ValueError("Inferno 仅允许板载 eno1")
    interfaces = json.loads(audio.read("ip","-j","-4","addr","show","dev",iface))
    if not interfaces or not {"UP","LOWER_UP","MULTICAST"} <= set(interfaces[0]["flags"]):
        return ""
    addrs = [i["local"] for i in interfaces[0]["addr_info"] if i["family"]=="inet"]
    if requested:
        return requested if requested in addrs else ""
    return addrs[0] if len(addrs)==1 else ""


class Clock:
    def __init__(self, root, iface, stack):
        self.root = root
        path = root / "statime.toml"
        path.write_text(clock_config(iface,root))
        cmd = [str(PREFIX / "bin/statime"), "-c", str(path)]
        if os.getenv("FLOW8_RT_CPUS"):
            cmd = ["taskset","-c",os.environ["FLOW8_RT_CPUS"]]+cmd
        self.proc = audio.process(stack, cmd)
        self.socket = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM))
        path = root / "inferno-probe"
        path.unlink(missing_ok=True)
        self.socket.bind(str(path))
        stack.callback(path.unlink,missing_ok=True)
        self.socket.setblocking(False)
        self.last = self.requested = 0
        self.good = 0
        self.sample = None

    def status(self):
        if self.proc.poll() is not None:
            raise RuntimeError("Statime 已退出，请检查时钟日志及 UDP 319/320")
        now = time.monotonic()
        state = "等待时钟"
        self.metrics = {"ptp_offset_ns":None}
        try:
            if not self.requested:
                self.socket.sendto(b"", str(self.root / "inferno-clock"))
                self.requested = now
            state = observation(self.root,self.metrics)
            while True:
                try:
                    data = self.socket.recv(128)
                except BlockingIOError:
                    break
                sample = clock_filter.decode(data)
                if sample is not None:
                    self.sample = sample
                    self.last = now
        except (OSError, KeyError, ValueError, IndexError, TypeError):
            state = "等待时钟"
        ready = str(state).lower()=="slave" and now-self.last<3 and self.last>0
        self.good = self.good+1 if ready else 0
        return self.good>=3, str(state)


class Returns:
    def __init__(self, stack):
        self.last = time.monotonic()
        self.meters = audio.silence()[:4]
        self.proc = subprocess.Popen(client_cmd(RX_METER,4), stdout=subprocess.PIPE)
        reader = threading.Thread(target=self.read, daemon=True)
        stack.callback(self.proc.stdout.close)
        stack.callback(reader.join, 2)
        stack.callback(audio.stop,self.proc)
        reader.start()

    def read(self):
        size = 2400*4*4
        while True:
            block = self.proc.stdout.read(size)
            if len(block)!=size:
                return
            self.meters = audio.levels(block,self.meters)
            self.last = time.monotonic()


def identity(iface):
    mac = Path("/sys/class/net",iface,"address").read_text().strip()
    return "02" + hashlib.sha256(("flow8-inferno:"+mac).encode()).hexdigest()[:14]


def supervise(a,directory,status):
    # Keep the existing USB meter path active while waiting for a PTP leader.
    if a.iface!="eno1" or a.mode not in MODES:
        raise ValueError("请选择 FLOW 8 板载音频网口 eno1")
    direct = getattr(a,"native",False) or os.getenv("FLOW8_NATIVE")=="1"
    playback = a.mode == "inferno-return"
    ident = identity(a.iface)
    pw.QUANTUM = Q
    status.returns = None
    status.update("waiting","等待板载网口",name=NAME,streams=[],ptp="PTPv1",quantum=Q,
                  rx_meters=[],clock="virtual",active_patch=None,engine="native" if direct else "pipewire")
    os.environ.update(PIPEWIRE_RUNTIME_DIR=str(directory), PIPEWIRE_REMOTE=pw.SERVER)
    with ExitStack() as stack:
        # Pin address when the sound server starts. Rebuild on link changes.
        ip = interface_ip(a.iface,a.ip)
        if ip and not direct:
            alsa_env(directory,alsa_device("inferno",NAME,ident,ip,directory/"inferno-clock"))
        capture = stack.enter_context(ExitStack())
        server = audio.start_pw(capture,directory,pw.server_config(a.card),"server")
        audio.wait_for(server,lambda g:pw.ports(g,pw.INPUT,"out",10))
        meter = subprocess.Popen(pw.meter_command(),stdout=subprocess.PIPE)
        reader = threading.Thread(target=status.meter_loop,args=(meter.stdout,),daemon=True)
        capture.callback(meter.stdout.close)
        capture.callback(reader.join,2)
        capture.callback(audio.stop,meter)
        reader.start()
        audio.connect(meter,audio.METERS)
        status.last = time.monotonic()
        clock = Clock(directory,a.iface,stack) if ip else None
        rx = None
        while True:
            if interface_ip(a.iface,a.ip)!=ip:
                raise audio.DeviceLost("板载网口链路已改变")
            if server.poll() is not None or time.monotonic()-status.last>1.5:
                raise RuntimeError("USB 电平中断")
            if not audio.capture_state(a.card)[1]:
                raise audio.DeviceLost("USB 采集丢失")
            if not clock:
                status.update("waiting","等待 eno1 接入音频网络，USB 采集继续",ip="")
            else:
                ready, state = clock.status()
                if not ready and rx:
                    raise audio.DeviceLost("PTPv1 失锁，已停止收发")
                if not ready:
                    status.update("waiting","等待 Dante PTPv1 主时钟和虚拟时钟更新",ip=ip,ptp=state)
                elif direct:
                    if __package__:
                        from . import native
                    else:
                        import native
                    import resource
                    if resource.getrlimit(resource.RLIMIT_RTPRIO)[0] < native.rr_priority():
                        status.update("waiting","原生引擎需要实时调度权限，继续采集 USB",ip=ip,ptp=state)
                        time.sleep(.4)
                        continue
                    # Release the single USB handle only after PTP is ready.
                    capture.close()
                    return native.run(a,directory,status,clock,stack,ip,ident,interface_ip)
                elif not rx:
                    status.update("waiting","初始化 Inferno 收发",ip=ip,ptp=state)
                    create(adapter(TX,"inferno",10,False))
                    create(adapter(RX,"inferno",4,True))
                    rx = Returns(stack)
                    status.returns = rx
                    if playback:
                        create(adapter(RETURN,a.card,4,False,None))
                    patch = dante_patch.load()
                    links = routes(playback,patch)
                    connect(server,links)
                    rx.last = time.monotonic()
                else:
                    updated = dante_patch.load()
                    if updated != patch:
                        new_links = routes(playback,updated)
                        connect(server,new_links,links)
                        links, patch = new_links, updated
                    verify(audio.graph(),links)
                    if time.monotonic()-rx.last>1.5:
                        raise RuntimeError("Inferno 返回电平中断")
                    status.update("running","本机收发已运行，请在 Dante Controller 订阅",ptp=state,ip=ip,
                                  rx_meters=rx.meters,active_patch=patch)
            time.sleep(.4)
