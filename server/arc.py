"""Dante channel discovery and subscriptions. Only talk to local Avahi ARC services."""
import ipaddress
import json
import logging
import secrets
import socket
import struct
import subprocess

LOG = logging.getLogger("flow8.arc")
NAME, COUNTS, TX, LABELS, RX, ASSIGN, REMOVE = 0x1002, 0x1000, 0x2000, 0x2010, 0x3000, 0x3010, 0x3014
MORE = 0x8112


class RouteError(Exception):
    pass


def discover(interface):
    if not interface:
        raise RouteError("未配置 Dante 网卡")
    info = json.loads(subprocess.check_output(
        ["ip", "-j", "-4", "addr", "show", "dev", interface], timeout=2))
    addresses = [ipaddress.ip_interface(f"{a['local']}/{a['prefixlen']}")
                 for dev in info for a in dev["addr_info"] if a["family"] == "inet"]
    if not addresses:
        raise RouteError("Dante 网卡没有 IPv4 地址")
    rows = subprocess.check_output(["avahi-browse", "-rtp", "_netaudio-arc._udp"],
                                   timeout=4, text=True)
    peers = {}
    for row in rows.splitlines():
        fields = row.split(";", 9)
        if len(fields) < 9 or fields[:3] != ["=", interface, "IPv4"] or fields[8] != "4440":
            continue
        ip = ipaddress.ip_address(fields[7])
        for address in addresses:
            if ip in address.network and not (ip.is_multicast or ip.is_loopback or ip.is_unspecified):
                peers[str(ip)] = str(address.ip)
                break
    return peers


def string(data, offset):
    if not offset:
        return ""
    if not 10 <= offset < len(data):
        raise RouteError("通道名称偏移无效")
    end = data.find(b"\0", offset)
    if end < 0 or end-offset > 255:
        raise RouteError("设备返回的名称无效")
    return data[offset:end].decode("utf-8")


def request(local, ip, opcode, body=b""):
    seq = secrets.randbelow(65535)+1
    packet = struct.pack("!5H", 0x27ff, 10+len(body), seq, opcode, 0) + body
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((local, 0))
        sock.connect((ip, 4440))
        sock.settimeout(.42)
        sock.send(packet)
        data = sock.recv(65535)
    if len(data) < 10:
        raise RouteError("设备响应不完整")
    magic, length, echo, operation, result = struct.unpack_from("!5H", data)
    if (magic, length, echo, operation) != (0x27ff, len(data), seq, opcode):
        raise RouteError("设备响应不匹配")
    if result != 1 and not (opcode in (TX, LABELS, RX) and result == MORE):
        raise RouteError(f"设备拒绝操作（0x{result:04X}）")
    return data, result


def channels(local, ip, opcode, total):
    size = {TX: 8, LABELS: 6, RX: 20}[opcode]
    out = {}
    start = 1
    while start <= total:
        data, result = request(local, ip, opcode, struct.pack("!3H", 1, start, 0))
        if len(data) < 12 or 12+data[11]*size > len(data):
            raise RouteError("通道列表不完整")
        for pos in range(12, 12+size*data[11], size):
            number, _, ref = struct.unpack_from("!3H", data, pos)
            if not start <= number <= total or number in out:
                raise RouteError("通道编号无效")
            if opcode == LABELS:
                out[number] = string(data, ref)
            elif opcode == TX:
                name = string(data, struct.unpack_from("!H", data, pos+6)[0])
                if not name:
                    raise RouteError("发送通道名称为空")
                out[number] = dict(id=number, name=name, label=name)
            else:
                tx, host, label, status = struct.unpack_from("!3HI", data, pos+6)
                source = [string(data, host), string(data, tx)] if tx or host else None
                if (source and not all(source)) or (not source and status):
                    raise RouteError("接收通道来源不完整")
                out[number] = dict(id=number, label=string(data, label) or f"{number:02}",
                                   source=source, status=status & 0xffff)
        if result != MORE:
            break
        if not data[11]:
            raise RouteError("分页没有返回通道")
        start = max(out)+1
    if opcode != LABELS and len(out) != total:
        raise RouteError("通道数量与设备不符")
    return dict(sorted(out.items()))


def read_device(local, ip):
    name = string(request(local, ip, NAME)[0], 10)
    counts = request(local, ip, COUNTS)[0]
    if not name or len(counts) < 16:
        raise RouteError("无法确认设备名称或通道数")
    nt, nr = struct.unpack_from("!2H", counts, 12)
    if max(nt, nr) > 512:
        raise RouteError("通道数量超出支持范围")
    tx = channels(local, ip, TX, nt)
    try:
        for i, label in channels(local, ip, LABELS, nt).items():
            if label:
                tx[i]["label"] = label
    except (OSError, RouteError, UnicodeError):
        LOG.debug("No optional TX labels on %s", ip)
    rx = channels(local, ip, RX, nr)
    return dict(name=name, ip=ip, tx=list(tx.values()), rx=list(rx.values()))


def subscription(number, source):
    if source is None:
        return REMOVE, struct.pack("!3H", 1, 0, number)
    host, channel = (name.encode("utf-8")+b"\0" for name in source)
    # ARC uses absolute offsets. Reserve the same string table space as NetAudio.
    record = struct.pack("!4H", 0x0201, number, 52, 52+len(channel))
    return ASSIGN, record.ljust(42, b"\0") + channel + host
