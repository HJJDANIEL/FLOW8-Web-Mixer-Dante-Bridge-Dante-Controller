"""Linux adapters. All mixer writes are serialized on one asyncio loop."""
import asyncio
import logging
import os
import re
import time
from collections import OrderedDict, deque

from . import ble_read
from .app import feedback
from .audio import subprocess
from .protocol import DUMP_REQUEST, DUMP_SIZE, snapshot_names, unpack_sysex, linked_writes

LOG = logging.getLogger("flow8")
LOGIN = bytes.fromhex("3901FD062B0639F17FE7B7278B8F355A495C2A")
CHARACTERISTIC = "0034594a-a8e7-4b1a-a6b1-cd5243059a57"


async def run_cmd(*cmd, timeout=3):
    async with subprocess(*cmd) as proc:
        out, error = await asyncio.wait_for(proc.communicate(), timeout)
        result = (out + error).decode(errors="replace").strip()
        if proc.returncode:
            raise OSError(result[-160:] or f"{cmd[0]} 退出码 {proc.returncode}")
        return result


def frames(chunk, buf):
    # alsa-utils emits either F000203221... or F0 00 20 32 21 ...
    for b in bytes.fromhex(chunk.decode("ascii")):
        if b == 0xf0:
            buf.clear()
            buf.append(b)
        elif buf and b < 0xf8:
            # Real-time MIDI bytes may be interspersed in a SysEx message.
            buf.append(b)
            if b == 0xf7:
                if buf[1:5] == bytes.fromhex("00 20 32 21"):
                    yield bytes(buf)
                buf.clear()
            elif len(buf) >= DUMP_SIZE:
                buf.clear()


def valid_address(address):
    return isinstance(address, str) and bool(re.fullmatch(r"(?i)([0-9a-f]{2}:){5}[0-9a-f]{2}", address))


class Devices:
    def __init__(self, mixer):
        self.mixer = mixer
        self.status = mixer.status
        self.midi = mixer.args.midi
        self.ble_task = None
        self.ble = None
        self.gatt_lock = asyncio.Lock()
        self.mix_received = asyncio.Event()
        self.pending = deque()
        self.available = asyncio.Event()
        self.expected = {}
        self.last_write = 0
        self.dump_started = None

    def start(self):
        # Only a configured device can be contacted during startup. Never
        # select a different mixer if the configured device is unavailable.
        address = os.getenv("FLOW8_BLE_ADDRESS", "").strip()
        if address:
            if valid_address(address):
                self.ble_task = asyncio.create_task(self.connect(None, {
                    "cmd": "ble_connect", "address": address,
                }))
            else:
                self.ble_status("error", "FLOW8_BLE_ADDRESS 格式无效，请手动连接")
        return [asyncio.create_task(self.receive()), asyncio.create_task(self.transmit())]

    def on_frame(self, frame):
        started, self.dump_started = self.dump_started, None
        if started is not None and started < self.last_write:
            # A newer write finished while this snapshot was travelling.
            # Keep the new values until the next complete mixer read.
            return
        try:
            self.mixer.receive_dump(unpack_sysex(frame))
        except ValueError as exc:
            self.status["dump_error"] = str(exc)
            return
        self.verify_readback()

    def verify_readback(self):
        # A successful write only proves transport. Check two fresh readings.
        mismatches = []
        for key, (target, strikes) in list(self.expected.items()):
            bucket, channel, prop = key
            if self.mixer.state[bucket][channel][prop] == target:
                del self.expected[key]
            elif strikes:
                mismatches.append(f"{channel} {prop}")
                del self.expected[key]
            else:
                self.expected[key] = target, 1
        if mismatches:
            self.status.update(verify_error="设备回读与写入不符 · " + ", ".join(mismatches),
                               verify_ts=time.time())

    async def read_midi(self, stream):
        # amidi -d prints a newline BEFORE the next message. Reading by
        # line would hold a complete F7 trailer until the next message.
        buf, nibble = bytearray(), b""
        while chunk := await stream.read(8192):
            data = nibble + b"".join(chunk.split())
            end = len(data) & ~1
            nibble = data[end:]
            self.status["midi_rx"] += end // 2
            for frame in frames(data[:end], buf):
                self.on_frame(frame)

    async def receive(self):
        while True:
            try:
                async with subprocess("amidi", "-p", self.midi, "-d") as proc:
                    await asyncio.sleep(.1)
                    if proc.returncode is None:
                        self.status.update(midi="run", midi_error="")
                    await self.read_midi(proc.stdout)
                    msg = (await proc.stderr.read(512)).decode(errors="replace").strip()
                    raise OSError(msg[:160] or "amidi 接收已退出")
            except (OSError, ValueError) as exc:
                self.status.update(midi="error", midi_error=str(exc)[:160])
                await asyncio.sleep(2)

    def enqueue(self, ws, request, write):
        if write.transport == "ble" and self.ble is None:
            raise ValueError("蓝牙未连接")
        if len(self.pending) >= 512:
            raise ValueError("指令队列已满，请稍后重试")
        self.pending.append((ws, request, write, self.ble))
        self.available.set()

    async def fresh_mix(self, client):
        # Only a complete BLE frame accepted after the write guard can wake us.
        self.mix_received.clear()
        await asyncio.wait_for(self.mix_received.wait(), 3)
        if self.ble is not client or self.mixer.state.get("src") != "ble":
            raise ConnectionError("蓝牙会话已变化")

    async def send_group(self, client, batch):
        if self.ble is not client:
            raise ConnectionError("蓝牙会话已结束")
        try:
            if batch[0].transport == "ble":
                for part in batch:
                    await self.gatt(client, part.data)
                    self.sent(part)
            else:
                packet = b"".join(part.data for part in batch)
                await run_cmd("amidi", "-p", self.midi, "-S", packet.hex(" "))
                for part in batch:
                    self.sent(part)
        except Exception as exc:
            raise OSError(str(exc)[:120] or "设备写入超时") from exc

    async def transmit(self):
        while True:
            await self.available.wait()
            if self.pending and self.pending[0][1]["cmd"] == "cc":
                await asyncio.sleep(.004)
            # Coalesce continuous controls inside a 4 ms window, never across
            # program changes, different transports, confirmed writes or taps.
            while self.pending:
                ws, request, write, client = self.pending.popleft()
                try:
                    if write.transport == "ble":
                        if client is None or client is not self.ble:
                            raise ValueError("蓝牙会话已结束")
                        for part in linked_writes(request,write,self.mixer.state):
                            await self.gatt(client, part.data)
                            self.sent(part)
                        if request.get("op") == "snapshot":
                            await asyncio.sleep(.25)
                            await self.gatt(client, bytes.fromhex("07 01 08"))
                        if request.get("op") == "footswitch":
                            await self.gatt(client, bytes.fromhex("26 01 03 2A"))
                        await feedback(ws, request)
                    else:
                        await self.midi_batch((ws, request, write))
                except Exception as exc:
                    msg = str(exc)[:160] or "设备写入超时"
                    self.status["ble_error" if write.transport == "ble" else "midi_error"] = msg
                    await feedback(ws, request, msg)
            self.available.clear()

    async def midi_batch(self, first):
        batch = [first]
        if first[1]["cmd"] == "cc" and not first[1].get("confirm"):
            while self.pending and len(batch) < 128:
                ws, request, write, _ = self.pending[0]
                if request["cmd"] != "cc" or request.get("confirm"):
                    break
                self.pending.popleft()
                batch.append((ws, request, write))
        latest = OrderedDict()
        for item in batch:
            key = item[2].data[:2]
            latest[key] = item
            latest.move_to_end(key)
        # Keep both MIDI targets in the same amidi call, even during a drag.
        parts = OrderedDict()
        for _, req, write in latest.values():
            for part in linked_writes(req,write,self.mixer.state):
                parts[part.data[:2]] = part
        packet = b"".join(part.data for part in parts.values())
        try:
            await run_cmd("amidi", "-p", self.midi, "-S", packet.hex(" "))
        except (OSError, asyncio.TimeoutError) as exc:
            msg = str(exc)[:160] or "MIDI 写入超时"
            self.status["midi_error"] = msg
            for ws, req, _ in batch:
                await feedback(ws, req, msg)
            return
        if self.status["midi"] == "run":
            self.status["midi_error"] = ""
        for write in parts.values():
            self.sent(write)
        for ws, req, write in batch:
            await feedback(ws, req, coalesced=latest[write.data[:2]][2] is not write)

    def sent(self, write):
        if write.changes:
            self.last_write = time.monotonic()
        if ("last_snapshot",) in write.changes:
            self.expected.clear()
            self.mixer.state["settings"].pop("fx_mute", None)
        for key, val in write.changes.items():
            if len(key) == 3 and key[-1] in ("mute", "solo", "phantom"):
                self.expected[key] = val, 0
                self.status["verify_error"] = ""
        write.apply(self.mixer.state)
        self.mixer.dirty = True

    def ble_status(self, value, error=""):
        self.status.update(ble=value, ble_error=error)
        if value!="connected" and self.status.get("read_source")=="ble":
            self.status["dump_ts"]=0
        self.mixer.dirty = True

    async def disconnect(self):
        if self.ble_task and not self.ble_task.done():
            self.ble_task.cancel()
            await asyncio.gather(self.ble_task, return_exceptions=True)
        self.ble = None
        self.ble_status("idle")

    async def connection(self, ws, request):
        if request["cmd"] == "ble_disconnect":
            await self.disconnect()
            return
        if self.ble_task and not self.ble_task.done():
            raise ValueError("蓝牙正在使用，请先断开")
        if request["cmd"] == "ble_connect":
            if not valid_address(request.get("address")):
                raise ValueError("蓝牙地址无效")
        self.ble_task = asyncio.create_task(self.connect(ws, request))

    async def connect(self, ws, request):
        try:
            from bleak import BleakScanner
            if request["cmd"] == "ble_connect":
                address = request["address"]
            else:
                self.ble_status("scanning")
                found = await BleakScanner.discover(timeout=8, return_adv=True)
                devices = []
                for addr, (device, adv) in found.items():
                    name = adv.local_name or device.name or ""
                    if name.upper().startswith("FLOW"):
                        devices.append(dict(name=name, address=addr, rssi=adv.rssi))
                devices.sort(key=lambda d: -(d["rssi"] or -999))
                if request["cmd"] == "ble_scan":
                    if not ws.closed:
                        await ws.send_json(dict(t="scan", devices=devices))
                    self.ble_status("idle")
                    return
                if not devices:
                    raise ValueError("未发现 FLOW 8，请在调音台开启 PAIR APP")
                if len(devices) != 1:
                    raise ValueError("发现多个 FLOW 设备，请扫描后选择")
                address = devices[0]["address"]
            retries = 0
            while True:
                self.ble_status("connecting")
                started = time.monotonic()
                try:
                    await self.session(address)
                    return
                except Exception as exc:
                    self.ble = None
                    # A later dropout gets its own retries after a stable session.
                    if self.status.get("ble") == "connected" and time.monotonic() - started >= 45:
                        retries = 0
                    if retries >= 2:
                        raise
                    retries += 1
                    self.ble_status("connecting", f"重连 {retries}/2 · {str(exc)[:120]}")
                    await asyncio.sleep(1.5 if retries == 1 else 5)
        except Exception as exc:
            msg = str(exc)[:160] or "蓝牙连接超时"
            self.ble_status("error", msg)
            if ws is None:
                LOG.warning("FLOW 8 蓝牙自动连接失败 %s", msg)
            elif request["cmd"] == "ble_scan" and not ws.closed:
                await ws.send_json(dict(t="scan", devices=[], err=msg))
            else:
                await feedback(ws, {"cmd": request["cmd"]}, msg)
        finally:
            self.ble = None

    async def gatt(self, client, packet):
        async with self.gatt_lock:
            if not client.is_connected:
                raise ConnectionError("FLOW 8 蓝牙已断开")
            if packet == DUMP_REQUEST:
                self.dump_started = time.monotonic()
            await asyncio.wait_for(client.write_gatt_char(CHARACTERISTIC, packet, response=True), 5)

    async def session(self, address):
        from bleak import BleakClient, BleakScanner
        # BlueZ 5.64 drops temporary devices when discovery ends. Connect
        # during discovery and then attach Bleak to the live BlueZ session.
        async with BleakScanner():
            await asyncio.sleep(1.5)
            response = await run_cmd("bluetoothctl", "connect", address, timeout=25)
            if "successful" not in response.lower():
                raise ConnectionError("蓝牙未连接，请在机身开启 PAIR APP 后重试")
        async with BleakClient(address, timeout=15) as client:
            await self.gatt(client, LOGIN)
            parts = ble_read.Parts()
            reply = asyncio.Event()
            requested = last_meter = 0.
            self.status.update(ble_reads=0, ble_bad=0, ble_meters=None)
            self.mixer.state.pop("snap_names", None)
            self.mixer.state.pop("dev", None)

            def notify(_, packet):
                nonlocal last_meter
                now = time.monotonic()
                if packet[:1] == b'\x38':
                    try:
                        values = parts.feed(packet)
                    except ValueError:
                        self.status["ble_bad"] += 1
                        self.status["dump_error"] = "无法解析蓝牙状态，保留上次读数"
                        return
                    if values and requested and now-requested < .45:
                        reply.set()
                        self.status["ble_reads"] += 1
                        self.status["ble_ms"] = round(1000*(now-requested))
                        if requested > self.last_write + .16 and not self.pending:
                            self.mixer.receive_state(values)
                            self.verify_readback()
                            self.mix_received.set()
                    return
                if len(packet)==20 and packet[:2]==bytes([34,1]) and sum(packet[:-1])%256==packet[-1]:
                    last_meter = now
                    self.status["ble_meters"] = [round(ble_read.FADER[x],1) for x in packet[2:14]]
                    return
                if (len(packet)==6 and packet[:4]==bytes([0x25,1,3,1])
                        and packet[4] in (0,1) and sum(packet[:-1])%256==packet[-1]):
                    self.mixer.state["footswitch"] = packet[4]
                    self.mixer.dirty = True
                names = snapshot_names(packet)
                if names is not None:
                    self.mixer.state["snap_names"] = names
                    self.mixer.dirty = True

            try:
                await client.start_notify(CHARACTERISTIC, notify)
                await self.gatt(client, ble_read.METERS)
                await self.gatt(client, bytes.fromhex("07 01 08"))
                await self.gatt(client, bytes.fromhex("26 01 03 2A"))
            except Exception as exc:
                LOG.info("快照名称通知不可用 %s", exc)
            try:
                info = {}
                for key, prefix in (("api", "0035"), ("fw", "0036")):
                    raw = await client.read_gatt_char(prefix + CHARACTERISTIC[4:])
                    info[key] = int.from_bytes(raw, "little")
                self.mixer.state["dev"] = info
            except Exception as exc:
                LOG.info("设备信息不可用 %s", exc)
            self.ble = client
            self.status.update(ble_address=address)
            self.ble_status("connected")
            try:
                while True:
                    # Let a drag finish before a poll, but keep a bounded
                    # interval so another client's controls remain visible.
                    deadline = time.monotonic() + .5
                    while time.monotonic() - self.last_write < .1 and time.monotonic() < deadline:
                        await asyncio.sleep(.05)
                    if time.monotonic()-last_meter > .85:
                        self.status["ble_meters"] = None
                    reply.clear()
                    parts = ble_read.Parts()
                    requested = time.monotonic()
                    await self.gatt(client, ble_read.MIX)
                    try:
                        await asyncio.wait_for(reply.wait(), .42)
                        await asyncio.sleep(max(.025, requested+.21-time.monotonic()))
                    except asyncio.TimeoutError:
                        self.status["ble_bad"] += 1
                    requested = 0.
            finally:
                self.status["ble_meters"] = None
                self.ble = None
