"""Private PipeWire graph for one 10-channel FLOW 8 and one or two RTP sinks."""

import json
import os

# The graph can deliver two or more 1 ms packets per cycle. PipeWire's RTP
# timer paces them individually. Keep ptime fixed regardless of USB buffering.
QUANTUM = int(os.environ.get("FLOW8_QUANTUM", "144"))
if QUANTUM not in (48, 96, 144, 192):
    raise ValueError("FLOW8_QUANTUM requires 48, 96, 144 or 192 frames")


PORTS = {"mode": "dsp", "monitor": False, "control": False, "position": "aux"}
SERVER = "flow8"
INPUT = "flow8.capture"
METER = "flow8.meters"
DRIVER = "flow8.ptp"
PTP_SOCKET = "/run/flow8-ptp4lro"
SAP_IP = "239.255.255.255"
SAP_PORT = 9875


def modules(*names):
    return [{"name": "libpipewire-module-rt", "flags": ["ifexists", "nofail"]}] + [
        {"name": "libpipewire-module-" + name} for name in names
    ]


def config(**sections):
    # SPA-JSON accepts JSON arrays and objects on the right of each '='.
    return "\n".join(key.replace("_", ".", 1).replace("_", "-") + " = " + json.dumps(value, indent=2)
                     for key, value in sections.items()) + "\n"


def aux(count):
    return [f"AUX{i}" for i in range(count)]


def server_config(card):
    # No session manager here. Only the supplied ALSA PCM is enumerated.
    return config(
        context_properties={
            "core.daemon": True, "core.name": SERVER,
            "default.clock.rate": 48000, "default.clock.allowed-rates": [48000],
            "clock.power-of-two-quantum": False,
            "default.clock.quantum": QUANTUM, "default.clock.min-quantum": QUANTUM,
            "default.clock.max-quantum": QUANTUM,
        },
        context_spa_libs={
            "support.*": "support/libspa-support",
            "audio.convert.*": "audioconvert/libspa-audioconvert",
            "audio.adapt": "audioconvert/libspa-audioconvert",
            "audio.mixer.*": "audiomixer/libspa-audiomixer",
            "api.alsa.*": "alsa/libspa-alsa",
        },
        context_modules=modules("protocol-native", "profiler", "metadata",
                                "spa-node-factory", "client-node", "access",
                                "adapter", "link-factory"),
        context_objects=[{
            "factory": "adapter",
            "args": {
                "factory.name": "api.alsa.pcm.source",
                "node.name": INPUT, "media.class": "Audio/Source",
                "api.alsa.path": card, "api.alsa.period-size": QUANTUM,
                "api.alsa.period-num": 8, "api.alsa.use-chmap": False,
                "audio.format": "S32LE", "audio.rate": 48000, "audio.channels": 10,
                "audio.position": aux(10), "resample.disable": False,
                "priority.driver": 1000, "adapter.auto-port-config": PORTS,
            }
        }],
    )


def meter_command():
    props = {"node.name": METER, "adapter.auto-port-config": PORTS}
    return ["pw-cat", "--record", "--raw", "--target=0", f"--latency={QUANTUM}",
            "--rate=48000", "--channels=10", "--format=s32",
            "--channel-map=" + ",".join(aux(10)), "-P", json.dumps(props), "-"]


def sender_config(iface, ip, clock, streams, *, synced=True):
    # Match upstream pipewire-aes67.conf's exported clock driver. The capture
    # device follows that graph via adaptive resampling while RTP is active.
    driver = {
        "factory.name": "support.node.driver",
        "node.name": DRIVER, "node.group": DRIVER, "priority.driver": 100000,
        "clock.name": "clock.system.flow8", "resync.ms": 12 if clock == "software" else 1.5, "object.export": True,
    }
    if clock == "phc":
        driver["clock.interface"] = iface
    elif clock == "software":
        driver["clock.id"] = "tai"
    else:
        raise ValueError("Unknown clock")
    network = {"local.ifname": iface, "source.ip": ip, "net.ttl": 1, "net.loop": True}
    mods = modules("protocol-native", "client-node", "spa-node-factory", "adapter")
    mods.append({
        "name": "libpipewire-module-rtp-sap",
        "args": {
            **network, "sap.ip": SAP_IP, "sap.port": SAP_PORT,
            **({"ptp.management-socket": PTP_SOCKET} if synced else {}),
            "stream.rules": [{
                "matches": [{"sess.sap.announce": True}],
                "actions": {"announce-stream": {}},
            }],
        },
    })
    for stream in streams:
        count = stream["channels"]
        name = stream["name"]
        mods.append({
            "name": "libpipewire-module-rtp-sink",
            "args": {
                **network, "destination.ip": stream["address"],
                "destination.port": stream["port"], "net.mtu": 1280,
                "sess.min-ptime": 1, "sess.max-ptime": 1,
                "sess.name": name, "sess.media": "audio",
                "sess.ts-refclk": "ptp=traceable" if synced else "local", "sess.ts-offset": 0,
                "sess.ts-direct": False, "sess.latency.msec": max(3, QUANTUM // 24),
                "audio.format": "S24BE", "audio.rate": 48000,
                "audio.channels": count, "audio.position": aux(count),
                "node.channel-names": [f"USB{i + 1}" for i in range(stream["offset"], stream["offset"] + count)],
                "stream.props": {
                    "node.name": name, "media.class": "Audio/Sink",
                    "node.virtual": False, "device.api": "aes67",
                    "sess.sap.announce": True, "node.always-process": True, "source.ip": ip,
                    "node.group": DRIVER, "rtp.ntp": 0, "rtp.fetch-ts-refclk": synced,
                    "adapter.auto-port-config": PORTS,
                },
            },
        })
    return config(
        context_properties={"core.daemon": False},
        context_spa_libs={"support.*": "support/libspa-support",
                          "audio.convert.*": "audioconvert/libspa-audioconvert",
                          "audio.adapt": "audioconvert/libspa-audioconvert"},
        context_objects=[{"factory": "spa-node-factory", "args": driver}],
        context_modules=mods,
    )


def node(graph, name):
    nodes = [item for item in graph if item["type"] == "PipeWire:Interface:Node"
             and item["info"]["props"].get("node.name") == name]
    if len(nodes) != 1:
        raise RuntimeError(f"需要唯一 PipeWire 节点 {name}，找到 {len(nodes)} 个")
    result = nodes[0]
    if result["info"]["state"] == "error":
        raise RuntimeError(f"{name} 出错 " + str(result["info"].get("error")))
    return result


def ports(graph, name, direction, count):
    # Never sort by global object ID or a displayed port name. Port.id is
    # zero-based within each direction of the node. Require all positions.
    target = node(graph, name)["id"]
    found = {}
    for item in graph:
        if item["type"] != "PipeWire:Interface:Port":
            continue
        props = item["info"]["props"]
        if int(props.get("node.id", -1)) == target and props.get("port.direction") == direction:
            i = int(props["port.id"])
            if props.get("audio.channel") != f"AUX{i}" or i in found:
                raise RuntimeError(f"{name} 端口 {i} 的音频通道不匹配")
            found[i] = item["id"]
    if set(found) != set(range(count)):
        raise RuntimeError(f"{name} 需要 {count} 个 {direction} 端口，找到 {len(found)} 个")
    return [found[i] for i in range(count)]


def patch(graph, targets):
    source = ports(graph, INPUT, "out", 10)
    pairs = []
    for dest in targets:
        inputs = ports(graph, dest["name"], "in", dest["channels"])
        pairs.extend((source[dest["offset"] + i], inp) for i, inp in enumerate(inputs))
    return pairs


def verify(graph, targets):
    active = {(item["info"]["output-port-id"], item["info"]["input-port-id"])
              for item in graph if item["type"] == "PipeWire:Interface:Link"
              and item["info"]["state"] == "active"}
    if set(patch(graph, targets)) - active:
        raise RuntimeError("PipeWire 连线未全部激活")
    expected = [INPUT, *(dest["name"] for dest in targets)]
    if any(dest["name"] != METER for dest in targets):
        expected.append(DRIVER)
    for name in expected:
        if node(graph, name)["info"]["state"] != "running":
            raise RuntimeError(f"{name} 未运行")
