"""Single-origin HTTP and WebSocket interface for FLOW 8."""
import asyncio
import base64
from collections import deque
import hmac
import json
import logging
import os
import re
import secrets
from pathlib import Path
import time
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

from bridge import dante_patch
from .audio import HZ, capture, silence
from .demo import demo_state
from .desk import Desk
from .network_routes import NetworkRoutes
from .trends import Trends
from .restore import recall
from .protocol import empty_state, encode, parse_dump, linked_writes

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "web"
LOG = logging.getLogger("flow8")
EXTENSIONS = {".js", ".mjs", ".css", ".json", ".png", ".svg", ".ico", ".woff", ".woff2", ".webp"}
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class Mixer:
    def __init__(self, args):
        self.args = args
        self.state = demo_state() if args.demo else empty_state()
        self.meters = silence()
        self.status = dict(
            demo=args.demo, capture="stop", xruns=0, midi_rx=0,
            midi="run" if args.demo else "off", ble="connected" if args.demo else "idle",
            dump_ts=0, read_source="", aes67=dict(state="off", streams=[]))
        self.desk = Desk(self.status,None if args.demo else Path.home()/".config/flow8")
        self.clients = set()
        self.sessions = {}
        self.saved = {}
        self.audio_lock = asyncio.Lock()
        self.trends = Trends()
        self.restart_until = 0.
        if not args.demo and args.bridge_status:
            self.status["audio_iface"] = os.getenv("FLOW8_AUDIO_IFACE", "")
            self.status["audio_clock"] = os.getenv("FLOW8_AUDIO_CLOCK", "phc")
            plugin = Path.home() / ".local/flow8-inferno"
            self.status["inferno_enabled"] = (
                self.status["audio_iface"] == "eno1"
                and (plugin / "lib/libasound_module_pcm_inferno.so").is_file()
                and os.access(plugin / "bin/statime", os.X_OK)
                and (ROOT / "bridge/inferno.py").is_file())
        if args.demo or self.status.get("inferno_enabled"):
            try:
                self.status["dante_patch"] = dante_patch.defaults() if args.demo else dante_patch.load()
            except (OSError, ValueError) as exc:
                self.status["dante_error"] = "无法读取 Dante 路由，请检查 dante.json"
                LOG.error("Dante patch error: %s", exc)
        self.status["snapshot_write"] = args.demo or os.getenv("FLOW8_SNAPSHOT_WRITE") == "1"
        self.history = deque(maxlen=4)
        self.taps = deque(maxlen=5)
        self.dirty = True
        self.devices = None
        self.restoring = False

    def receive_dump(self, raw):
        self.receive_state(parse_dump(raw))
        self.history.append(raw)

    def receive_state(self, new):
        for key in ("dev", "snap_names", "last_snapshot", "footswitch"):
            if key in self.state and key not in new:
                new[key] = self.state[key]
        # This is a commanded value only. The mixer does not expose it in a dump.
        if "fx_mute" in self.state["settings"]:
            new["settings"]["fx_mute"] = self.state["settings"]["fx_mute"]
        self.state = new
        # dump_ts remains the last complete read time for older web clients.
        self.status.update(dump_ts=new["ts"], read_source=new["src"], dump_error="")
        self.dirty = True

    def state_message(self):
        self.status["read_expired"] = time.time()-self.status["dump_ts"] > 7.5
        return {"t": "state", "state": self.state, "status": self.status}

    def simulate(self, write):
        if write.transport == "ble" and self.status["ble"] != "connected":
            raise ValueError("模拟蓝牙未连接")
        if write.data == bytes.fromhex("9f 00 64") and self.state["fx"]["FX2"]["preset"] <= 12:
            now = time.monotonic()
            if self.taps and now - self.taps[-1] > 3:
                self.taps.clear()
            if not self.taps or now - self.taps[-1] >= .2:
                self.taps.append(now)
            if len(self.taps) >= 2:
                bpm = 60 * (len(self.taps) - 1) / (now - self.taps[0])
                self.state["settings"]["fx_bpm"] = round(bpm)
        if write.data[0] == 0xcf and write.transport == "midi":
            slot = write.data[1]
            if not self.state["snap_names"][slot-1]:
                raise ValueError("模拟快照为空")
            names = self.state["snap_names"]
            self.state = (json.loads(dumps(self.saved[slot-1])) if slot-1 in self.saved
                          else demo_state(slot))
            self.state["snap_names"] = names
        write.apply(self.state, demo=True)
        if write.changes.get(("settings","mon_link")):
            from copy import deepcopy
            bus = self.state["bus"]
            bus["MON2"] = deepcopy(bus["MON1"])
            for ch in self.state["ch"].values():
                ch["sends"][1] = ch["sends"][0]
            for fx in self.state["fx"]:
                bus[fx]["returns"][1] = bus[fx]["returns"][0]
                self.state["fx"][fx]["to_mon2"] = self.state["fx"][fx]["to_mon1"]
        self.dirty = True

    async def switch_audio(self, d):
        iface = self.status.get("audio_iface", "")
        clock = self.status.get("audio_clock")
        mode = d.get("mode")
        if (not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,14}", iface)
                or clock not in ("software", "phc")
                or mode not in ("meters","loopback","network-test","run","inferno","inferno-return")
                or d.get("confirm") is not True):
            raise ValueError("音频切换未启用或未经确认")
        if self.audio_lock.locked():
            raise ValueError("音频服务正在重启")
        if mode.startswith("inferno"):
            if iface != "eno1" or not self.status.get("inferno_enabled"):
                raise ValueError("Inferno 未安装或未启用板载音频网口")
            if mode == "inferno-return" and d.get("confirm_return") is not True:
                raise ValueError("回送 FLOW 8 需要单独确认")
        if mode in ("network-test", "run", "inferno", "inferno-return"):
            if (self.state["settings"].get("usb_mode") != 0
                    or not -1 <= time.time() - self.status["dump_ts"] <= 8):
                raise ValueError("请先连接蓝牙，确认最近回读为 RECORDING")
            mode += f" --iface {iface}" + ("" if mode.startswith("inferno") else f" --clock {clock}")
        from .hardware import run_cmd
        async with self.audio_lock:
            runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
            file = runtime / "flow8-mode.env"
            previous = file.read_text() if file.exists() else None
            try:
                file.write_text(f'FLOW8_AUDIO="{mode}"\n')
                await run_cmd("systemctl", "--user", "restart", "flow8-audio.service", timeout=15)
            except (OSError, asyncio.TimeoutError) as exc:
                if previous is None:
                    file.unlink(missing_ok=True)
                else:
                    file.write_text(previous)
                raise ValueError(f"切换失败 {exc}") from exc

    def patch_dante(self, d):
        if not (self.args.demo or self.status.get("inferno_enabled")) or d.get("confirm") is not True:
            raise ValueError("Dante 路由不可用或未经确认")
        if self.audio_lock.locked():
            raise ValueError("音频服务正在重启")
        patch = dante_patch.validate(d.get("patch"))
        base = dante_patch.validate(d.get("base"))
        if base != self.status.get("dante_patch"):
            raise ValueError("其他控制端已更改路由，请重新载入")
        if not self.args.demo:
            try:
                runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
                mode_file = runtime / "flow8-mode.env"
                mode = self.status["aes67"].get("mode")
                returning = mode == "inferno-return" or (
                    mode_file.exists() and "inferno-return" in mode_file.read_text())
                if returning and d.get("confirm_return") is not True:
                    raise ValueError("回送模式下更改路由需要单独确认")
                current = dante_patch.load()
                if current != base:
                    self.status["dante_patch"] = current
                    raise ValueError("服务器路由已变化，请重新载入")
                dante_patch.save(patch)
            except OSError as exc:
                raise ValueError("无法保存 Dante 路由") from exc
        self.status["dante_patch"] = patch
        self.dirty = True

    async def reset_stats(self, d):
        audio = self.status["aes67"]
        window = audio.get("stats_window")
        if (self.args.demo or not self.args.bridge_status or not window
                or audio.get("engine") != "native" or audio.get("state") != "running"):
            raise ValueError("当前引擎不支持重置统计")
        pid = audio["worker_pid"]
        if (self.audio_lock.locked() or d.get("worker_pid") != pid
                or d.get("since_ms") != window["since_ms"]):
            raise ValueError("统计或引擎已变化，请稍后重试")
        async with self.audio_lock:
            path = Path(self.args.bridge_status).with_name("stats-reset")
            token = max(int(time.time()*1000), window["since_ms"]+1)
            try:
                tmp = path.with_suffix(".tmp")
                tmp.write_text(f"{pid} {token}\n")
                tmp.replace(path)
                for _ in range(40):
                    await asyncio.sleep(.05)
                    current = self.status["aes67"]
                    if current.get("worker_pid") != pid:
                        break
                    if (current.get("stats_window") or {}).get("since_ms") == token:
                        LOG.info("Dante stability statistics reset, worker=%s since_ms=%s", pid, token)
                        return
                raise ValueError("未收到音频引擎重置确认，请检查统计时间")
            except OSError as exc:
                raise ValueError("无法写入统计重置请求") from exc
            finally:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    LOG.warning("Unable to clear stats reset request")

    async def restart_dante(self, d):
        audio = self.status["aes67"]
        if (self.args.demo or not self.args.bridge_status or not self.status.get("inferno_enabled")
                or audio.get("mode") not in ("inferno","inferno-return")
                or audio.get("state") != "running" or not audio.get("worker_pid")
                or d.get("confirm") is not True or d.get("mode") != audio["mode"]
                or d.get("worker_pid") != audio.get("worker_pid")):
            raise ValueError("请检查当前 Dante 引擎并重新确认")
        if self.audio_lock.locked() or time.monotonic()<self.restart_until:
            raise ValueError("Dante 正在重启，请稍后再试")
        from .hardware import run_cmd
        async with self.audio_lock:
            try:
                await run_cmd("systemctl","--user","--no-block","restart","flow8-audio.service",timeout=4)
            except (OSError,asyncio.TimeoutError) as exc:
                raise ValueError("Dante 重启请求失败") from exc
            self.restart_until = time.monotonic()+20
            LOG.info("Dante restart requested via console, worker=%s",audio.get("worker_pid"))

    async def command(self, ws, d):
        cmd = d.get("cmd")
        if self.restoring:
            raise ValueError("快照正在恢复和校验，请稍后操作")
        if cmd == "restore":
            result = await recall(self, d)
            LOG.info("Snapshot recall verified: %s", result)
            await feedback(ws, d, **result)
            return
        if cmd == "restart_dante":
            await self.restart_dante(d)
        elif cmd == "reset_stats":
            await self.reset_stats(d)
        elif cmd == "dante_patch":
            self.patch_dante(d)
        elif cmd == "audio_mode":
            await self.switch_audio(d)
        elif cmd == "dumps":
            await ws.send_json(dict(t="dumps", d=[base64.b64encode(x).decode() for x in self.history]))
        elif cmd == "dump" and d.get("manual") is not True:
            # Old tabs ask for a dump after every edit. The BLE poll already
            # covers these reads. Only explicit diagnostic requests use 0x4B.
            pass
        elif cmd in ("ble_scan", "ble_connect", "ble_auto", "ble_disconnect"):
            if self.devices:
                await self.devices.connection(ws, d)
            elif cmd == "ble_scan":
                await ws.send_json(dict(t="scan", devices=[
                    dict(name="FLOW 8 DEMO", address="00:00:00:00:00:00", rssi=-41)]))
            else:
                self.status["ble"] = "idle" if cmd == "ble_disconnect" else "connected"
                self.dirty = True
        else:
            if cmd == "ble" and d.get("op") == "snapshot" and not self.status["snapshot_write"]:
                raise ValueError("服务器未开启机内快照写入")
            write = encode(d, self.state)
            if self.devices:
                if self.args.bridge_status and write.changes.get(("settings", "usb_mode")) == 1:
                    raise ValueError("网络音频桥接需要 USB Recording，已阻止切换至 Streaming")
                self.devices.enqueue(ws, d, write)
                return
            if write.data[0] in (0x12, 0x19, 0x32):
                if self.status["ble"] != "connected":
                    raise ValueError("模拟蓝牙未连接")
                idx = d["slot"]-1
                self.state["snap_names"][idx] = "" if d["edit"] == "delete" else d["text"]
                if d["edit"] == "save":
                    self.saved[idx] = json.loads(dumps(self.state))
                elif d["edit"] == "delete":
                    self.saved.pop(idx, None)
                self.dirty = True
            else:
                for item in linked_writes(d,write,self.state):
                    self.simulate(item)
        await feedback(ws, d)

    async def socket(self, request):
        origin = request.headers.get("Origin")
        if origin:
            try:
                target = urlsplit(origin)
                if target.scheme not in ("http", "https") or target.netloc.lower() != request.host.lower():
                    raise web.HTTPForbidden(text="同源连接要求未满足")
            except ValueError:
                raise web.HTTPForbidden(text="来源无效")
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=8192)
        await ws.prepare(request)
        self.clients.add(ws)
        token = request.cookies.get("flow8_session") if self.status.get("login_required") else None
        if token:
            self.sessions[ws] = token
        try:
            await ws.send_json(self.state_message(), dumps=dumps)
            await ws.send_json(dict(t="trend",rows=list(self.trends.rows)),dumps=dumps)
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    break
                d = {}
                try:
                    data = json.loads(msg.data)
                    if not isinstance(data, dict) or not isinstance(data.get("cmd"), str):
                        raise ValueError("缺少 cmd")
                    d = data
                    await self.command(ws, d)
                except (ValueError, TypeError, RecursionError, OverflowError) as exc:
                    await feedback(ws, d, str(exc)[:160])
        finally:
            self.clients.discard(ws)
            self.sessions.pop(ws, None)
        return ws

    async def publish(self):
        last_point = None
        while True:
            await asyncio.sleep(1 / HZ)
            self.trends.observe(self.status["aes67"],int(time.time()*1000))
            if not self.clients:
                continue
            self.status["read_expired"] = time.time()-self.status["dump_ts"] > 7.5
            state = dumps(self.state_message()) if self.dirty else None
            self.dirty = False
            msg = dict(t="m", m=self.meters, s=self.status)
            if self.trends.rows and self.trends.rows[-1] is not last_point:
                last_point = msg["point"] = self.trends.rows[-1]
            meters = dumps(msg)

            async def send(ws):
                if state:
                    await ws.send_str(state)
                await ws.send_str(meters)

            async def deliver(ws):
                try:
                    await asyncio.wait_for(send(ws), .25)
                except (asyncio.TimeoutError, ConnectionError, RuntimeError):
                    self.clients.discard(ws)
                    await ws.close()
            await asyncio.gather(*(deliver(ws) for ws in list(self.clients)))

    async def run(self, app):
        tasks = [asyncio.create_task(capture(self, self.args)), asyncio.create_task(self.publish())]
        if not self.args.demo:
            from .hardware import Devices
            tasks.append(asyncio.create_task(self.desk.backup(self)))
            self.devices = Devices(self)
            tasks.extend(self.devices.start())
        try:
            yield
        finally:
            if self.devices:
                await self.devices.disconnect()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def shutdown(self, app):
        await asyncio.gather(*(ws.close(code=1001) for ws in list(self.clients)), return_exceptions=True)


async def feedback(ws, d, error=None, **flags):
    if ws.closed or (error is None and "rid" not in d):
        return
    msg = {"t": "error" if error else "ack", "cmd": d.get("cmd"), "op": d.get("op"), **flags}
    if error:
        msg["error"] = error
    if "rid" in d:
        msg["rid"] = d["rid"]
    try:
        await ws.send_json(msg)
    except (ConnectionError, RuntimeError):
        pass


async def page(request):
    if request.path in ("/", "/index.html"):
        path = ROOT / "index.html"
    elif request.path == "/favicon.ico":
        path = STATIC / "favicon.ico"
    elif request.path == "/Check-Flow8.ps1":
        return web.FileResponse(ROOT / "bridge" / "Check-Flow8.ps1", headers={
            "Content-Type": "application/octet-stream",
            "Content-Disposition": 'attachment; filename="Check-Flow8.ps1"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        })
    else:
        name = request.match_info["asset"]
        if any(x in name for x in (":", "\\", "\x00")):
            raise web.HTTPNotFound()
        path = (STATIC / name).resolve()
        if (not path.is_relative_to(STATIC) or path.suffix.lower() not in EXTENSIONS
                or any(part.startswith(".") for part in path.relative_to(STATIC).parts)):
            raise web.HTTPNotFound()
    if not path.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers={
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    })


def create_app(args, password=None):
    auth = b"Basic " + base64.b64encode(("flow8:" + password).encode()) if password else None
    if not auth and args.host not in LOOPBACK:
        raise ValueError("远程监听需设置 FLOW8_PASSWORD 或 FLOW8_PASSWORD_FILE")

    sessions = {}
    cookie = "flow8_session"

    async def revoke(token):
        sessions.pop(token, None)
        for ws, key in list(mixer.sessions.items()):
            if key == token:
                await ws.close(code=4001)

    async def login(request):
        response = web.HTTPSeeOther("/")
        if not auth:
            raise response
        invalid = False
        if request.method == "POST":
            data = await request.post()
            supplied = str(data.get("username", "")) + ":" + str(data.get("password", ""))
            if hmac.compare_digest(supplied.encode(), ("flow8:" + password).encode()):
                await revoke(request.cookies.get(cookie))
                now = time.monotonic()
                for key in list(sessions):
                    if sessions.get(key,0) <= now:
                        await revoke(key)
                token = secrets.token_urlsafe(32)
                sessions[token] = now + 43200
                response.set_cookie(cookie, token, httponly=True, secure=request.secure,
                                    samesite="Strict", path="/")
                raise response
            invalid = True
        html = (ROOT / "login.html").read_text(encoding="utf-8")
        if invalid:
            html = html.replace("<!--error-->", '<p role="alert">用户名或登录码不正确</p>')
        return web.Response(text=html, content_type="text/html", status=401 if invalid else 200,
                            headers={"Cache-Control":"no-store","X-Frame-Options":"DENY"})

    async def logout(request):
        await revoke(request.cookies.get(cookie))
        response = web.HTTPSeeOther("/login")
        response.del_cookie(cookie, path="/")
        raise response

    @web.middleware
    async def protect(request, handler):
        origin = request.headers.get("Origin")
        if request.method == "POST" and origin and origin != f"{request.scheme}://{request.host}":
            raise web.HTTPForbidden()
        if auth:
            token = request.cookies.get(cookie)
            if sessions.get(token,0) > time.monotonic():
                sessions[token] = time.monotonic() + 43200
            elif request.path not in ("/login", "/favicon.ico"):
                # Keep explicit API clients working without issuing a browser challenge.
                if "Mozilla/" in request.headers.get("User-Agent","") or not hmac.compare_digest(
                        request.headers.get("Authorization", "").encode(), auth):
                    if request.path in ("/", "/index.html"):
                        raise web.HTTPSeeOther("/login")
                    raise web.HTTPUnauthorized()
        elif urlsplit("//" + request.host).hostname not in LOOPBACK:
            raise web.HTTPForbidden()
        return await handler(request)

    app = web.Application(middlewares=[protect])
    mixer = Mixer(args)
    mixer.status["login_required"] = bool(auth)
    app.router.add_get("/login", login)
    app.router.add_post("/login", login)
    app.router.add_post("/logout", logout)
    app.router.add_get("/", page)
    app.router.add_get("/index.html", page)
    app.router.add_get("/favicon.ico", page)
    app.router.add_get("/Check-Flow8.ps1", page)
    app.router.add_get("/web/{asset:.+}", page)
    app.router.add_get("/desk", mixer.desk.handle)
    app.router.add_post("/desk", mixer.desk.handle)
    network = NetworkRoutes(mixer.status.get("audio_iface"), args.demo)
    app.router.add_get("/network-routes", network.handle, allow_head=False)
    app.router.add_post("/network-routes", network.handle)
    app.router.add_get("/ws", mixer.socket)
    app.cleanup_ctx.append(mixer.run)
    app.on_shutdown.append(mixer.shutdown)
    return app
