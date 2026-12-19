"""On-demand Dante network matrix. No audio engine, USB patch or mixer writes."""
import asyncio
import copy
import logging
import subprocess
import threading
import time

from aiohttp import web

from . import arc
from .arc import RouteError

LOG = logging.getLogger("flow8.routes")
READ_ERRORS = (OSError, ValueError, subprocess.SubprocessError, RouteError)


def demo_devices():
    def device(name, ip, nt, nr):
        tx = [dict(id=i, name=f"{i:02}", label=f"TX {i}" if nt == 10 else f"{i:02}")
              for i in range(1, nt+1)]
        rx = [dict(id=i, label=f"{i:02}", source=None, status=0) for i in range(1, nr+1)]
        return dict(ip=ip, name=name, tx=tx, rx=rx)

    a = device("FLOW8-Inferno", "192.0.2.1", 10, 4)
    b = device("Yamaha-DM3", "192.0.2.2", 16, 16)
    b["rx"][0].update(source=[a["name"], "TX 1"], status=9)
    b["rx"][1].update(source=["Laptop", "02"], status=1)
    return [a, b]


def plan(devices, body):
    if not isinstance(body, dict) or body.get("confirm") is not True:
        raise RouteError("未确认路由修改")
    changes = body.get("changes")
    if not isinstance(changes, list) or not 1 <= len(changes) <= 32:
        raise RouteError("每次可修改 1 至 32 路")
    by_name = {d["name"]: d for d in devices}
    if len(by_name) != len(devices):
        raise RouteError("发现同名设备，请检查 Dante 网络")
    name = body.get("receiver")
    dest = by_name.get(name) if isinstance(name, str) else None
    if not dest or dest["ip"] != body.get("ip"):
        raise RouteError("接收设备已变化或离线")
    rx = {row["id"]: row for row in dest["rx"]}
    edits = {}
    for change in changes:
        if not isinstance(change, dict) or not {"rx", "base", "source"} <= change.keys():
            raise RouteError("修改内容不完整")
        n, source = change["rx"], change["source"]
        if type(n) is not int or n not in rx or n in edits:
            raise RouteError("接收通道无效或重复")
        if rx[n]["source"] != change["base"]:
            raise RouteError(f"RX {n} 已被修改，请刷新后重新选择")
        if source == change["base"]:
            raise RouteError("分配未发生变化")
        if source is not None:
            if not isinstance(source, list) or len(source) != 2 or not all(isinstance(x, str) for x in source):
                raise RouteError("发送通道无效")
            tx = by_name.get(source[0])
            if not tx or tx is dest or sum(c["label"] == source[1] for c in tx["tx"]) != 1:
                raise RouteError("发送通道已变化或离线")
        edits[n] = source
    return dest, edits


class NetworkRoutes:
    def __init__(self, interface, demo=False):
        self.interface = interface
        self.simulation = demo_devices() if demo else None
        self.lock = threading.Lock()
        self.cache = None
        self.peers = {}
        self.scanned = self.updated = 0.

    def snapshot(self, force=False):
        if self.simulation is not None:
            return dict(devices=copy.deepcopy(self.simulation), errors=[], demo=True)
        now = time.monotonic()
        if not force and self.cache and now-self.updated < 1.5:
            return self.cache
        if force or not self.scanned or now-self.scanned >= 15:
            self.peers = arc.discover(self.interface)
            self.scanned = now
        devices, errors = [], []
        for ip, local in self.peers.items():
            try:
                devices.append(arc.read_device(local, ip))
            except READ_ERRORS as e:
                LOG.warning("Dante read %s: %s", ip, e)
                errors.append(f"{ip} 读取失败")
        devices.sort(key=lambda d: d["name"].casefold())
        self.cache = dict(devices=devices, errors=errors, demo=False)
        self.updated = time.monotonic()
        return self.cache

    def apply(self, body):
        snap = self.snapshot(True)
        dest, edits = plan(snap["devices"], body)
        ip = dest["ip"]
        errors = []
        self.cache = None
        for n, wanted in edits.items():
            LOG.info("Dante %s RX %d %r -> %r", dest["name"], n, dest["rx"][n-1]["source"], wanted)
            if self.simulation is not None:
                actual = next(d for d in self.simulation if d["ip"] == ip)
                actual["rx"][n-1].update(source=wanted, status=9 if wanted else 0)
                continue
            try:
                arc.request(self.peers[ip], ip, *arc.subscription(n, wanted))
            except READ_ERRORS as e:
                LOG.warning("Dante RX %d write: %s", n, e)
                errors.append(f"RX {n} {e}" if isinstance(e, RouteError) else f"RX {n} 未收到确认")
                break
        if self.simulation is not None:
            snap = self.snapshot()
        else:
            # A write acknowledgement does not mean that audio is flowing.
            for delay in (.12, .35, .65):
                time.sleep(delay)
                try:
                    current = arc.channels(self.peers[ip], ip, arc.RX, len(dest["rx"]))
                except READ_ERRORS:
                    continue
                dest["rx"] = list(current.values())
                if all(current[i]["source"] == src for i, src in edits.items()):
                    break
            else:
                errors.append("部分修改未能回读确认，请刷新核对")
                snap = self.snapshot()
        found = next((d for d in snap["devices"] if d["name"] == dest["name"]), None)
        verified = [r["id"] for r in found["rx"] if r["id"] in edits and
                    r["source"] == edits[r["id"]]] if found else []
        LOG.info("Dante %s verified RX %s, errors %s", dest["name"], verified, errors)
        return dict(**snap, verified=verified, warnings=errors)

    def run(self, body, force):
        # Hold the lock inside the worker even if the requesting browser disconnects.
        with self.lock:
            return self.apply(body) if body is not None else self.snapshot(force)

    async def handle(self, request):
        if not self.interface and self.simulation is None:
            raise web.HTTPServiceUnavailable(text="未配置 Dante 网卡")
        body = None
        if request.method == "POST":
            if request.content_type != "application/json" or not request.headers.get("Origin"):
                raise web.HTTPForbidden()
            try:
                body = await request.json()
                if not isinstance(body, dict):
                    raise ValueError()
            except (ValueError, RecursionError):
                raise web.HTTPBadRequest(text="无效的路由请求")
        try:
            result = await asyncio.to_thread(self.run, body, request.query.get("refresh") == "1")
        except RouteError as e:
            raise web.HTTPConflict(text=str(e))
        except READ_ERRORS as e:
            LOG.warning("Dante discovery: %s", e)
            raise web.HTTPServiceUnavailable(text="无法读取 Dante 网络，请检查网卡和 Avahi")
        return web.json_response(result, headers={"Cache-Control": "no-store"})
