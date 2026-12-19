"""No hardware, ALSA or BLE access. Run python -m unittest discover -s tests -p test_server*.py."""
import asyncio
import json
import time
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

import aiohttp
from aiohttp.test_utils import TestClient, TestServer

from flow8d import arguments
from server.app import create_app, Mixer
from server.audio import read_bridge, silence, measure
from server.hardware import Devices, frames
from server.protocol import DUMP_PREFIX, FADER, encode, empty_state, parse_dump, snapshot_names, unpack_sysex


def dump_fixture():
    raw = bytearray(2622)
    raw[:4] = b"FLOW"
    raw[1164:1169] = b"Vox\0!"
    raw[1162] = 5
    raw[1048 + 15] = 1
    struct.pack_into("<f", raw, 24, 8.0)
    struct.pack_into("<f", raw, 24 + 15*4, -12.25)
    struct.pack_into("<f", raw, 24 + 4*(12*16 + 11), -45)
    struct.pack_into("<f", raw, 24 + 4*(15*16 + 15), -2)
    struct.pack_into("<H", raw, 2472 + 92, 4800)
    raw[2581] = 16
    return bytes(raw)


def packet(raw):
    buf = bytearray(DUMP_PREFIX)
    for n in range(0, len(raw), 6):
        block = raw[n:n+6]
        buf.append(sum((v >> 7) << i for i, v in enumerate(block)))
        buf.extend(v & 127 for v in block)
    return bytes(buf) + bytes.fromhex("00 00 00 f7")


class ProtocolTest(unittest.TestCase):
    def test_snapshot_edit_slot_and_name(self):
        state = dict(snap_names=[""] * 15)
        d = dict(cmd="ble", op="snapshot", edit="save", slot=4, text="Band", expected="", confirm=True)
        self.assertEqual(encode(d, state).data.hex(), "1901030442616e6496")
        self.assertEqual(encode(dict(d,edit="rename"), state).data.hex(), "3201030442616e64af")
        self.assertEqual(encode(dict(d,edit="delete"), state).data.hex(), "12010316")
        for override in [dict(confirm=False),dict(slot=16),dict(slot=0),dict(expected="changed")]:
            with self.assertRaises(ValueError):
                encode({**d,**override}, state)

    def test_roundtrip(self):
        raw = dump_fixture()
        data = packet(raw)
        buf = bytearray()
        self.assertEqual(list(frames(data[:42].hex(" ").encode(), buf)), [])
        self.assertEqual(list(frames(b"f8 " + data[42:].hex(" ").encode(), buf)), [data])
        self.assertEqual(list(frames(data.hex().upper().encode(), buf)), [data])
        self.assertEqual(unpack_sysex(data), raw)
        st = parse_dump(raw)
        self.assertEqual(st["ch"]["1"]["name"], "Vox")
        self.assertEqual(st["ch"]["1"]["icon"], 5)
        self.assertEqual(st["ch"]["1"]["level_db"], -12.2)
        self.assertEqual(st["bus"]["MAIN"]["level_db"], -2)
        self.assertEqual(st["bus"]["MAIN"]["mute"], 1)
        self.assertEqual(st["bus"]["MAIN"]["delay_ms"], 100)
        self.assertEqual(st["bus"]["FX1"]["returns"], [0, -45])
        self.assertEqual(st["fx"]["FX1"]["preset"], 16)
        self.assertEqual(snapshot_names(b"\x27\1\3Vox\0\0"), ["Vox", ""])
        self.assertIsNone(snapshot_names(b"\x27\1\5Vox\0"))

    def test_snapshot_names_utf8(self):
        raw = bytes.fromhex(
            "27 01 06 e5 90 ac e6 ad 8c 06 e7 94 b5 e5 bd b1 06 e5 bd 95 e9 9f b3 04 47 61 6d 65"
            "0c e5 a9 9a e7 a4 bc e6 8e 92 e7 bb 83 00 00 00 00 00 00 00 00 00 00 93")
        self.assertEqual(snapshot_names(raw)[:5], ["听歌", "电影", "录音", "Game", "婚礼排练"])

    def test_bad_dump(self):
        raw = dump_fixture()
        for broken in (raw[:99], b"BROK" + raw[4:], raw[:84] + struct.pack("<f", float("nan")) + raw[88:]):
            with self.assertRaises(ValueError):
                parse_dump(broken)
        with self.assertRaises(ValueError):
            unpack_sysex(packet(raw)[:-1])

    def test_midi_ranges(self):
        st = empty_state()
        bad = [
            dict(cmd="cc", ch=1, cc=12, v=127),
            dict(cmd="cc", ch=2, cc=12, v=127, confirm="yes"),
            dict(cmd="cc", ch=3, cc=12, v=127, confirm=True),
            dict(cmd="cc", ch=7, cc=9, v=50), dict(cmd="cc", ch=8, cc=5, v=0),
            dict(cmd="cc", ch=11, cc=8, v=0), dict(cmd="cc", ch=10, cc=9, v=0),
            dict(cmd="pc", ch=16, v=16, confirm=True),
            dict(cmd="pc", ch=16, v=0), dict(cmd="pc", ch=14, v=0), dict(cmd="pc", ch=2, v=10),
            dict(cmd="ble", op="phantom", id=2, v=1, confirm=True),
            dict(cmd="ble", op="lowcut", id=6, v=0, hz=250),
            dict(cmd="ble", op="setting", sid=5, v=1),
            dict(cmd="ble", op="send", id=9, src=3, db=-50),
            dict(cmd="ble", op="delay", id=10, samples=16369),
            dict(cmd="ble", op="phones", db=float("nan")),
            dict(cmd="ble", op="rename", id=1, text="主唱"),
            dict(cmd="cc", ch=True, cc=5, v=127),
        ]
        for d in bad:
            with self.subTest(d=d), self.assertRaises(ValueError):
                encode(d, st)
        self.assertEqual(encode(dict(cmd="pc", ch=16, v=15), st).data, b"\xcf\x0f")
        self.assertEqual(encode(dict(cmd="pc", ch=14, v=16), st).data, b"\xcd\x10")
        self.assertEqual(encode(dict(cmd="tap"), st).data, b"\x9f\x00\x64")
        self.assertEqual(encode(dict(cmd="cc", ch=2, cc=12, v=127, confirm=True), st).data, b"\xb1\x0c\x7f")

    def test_shadow(self):
        state = empty_state()
        for ch, cc, v in [(8, 12, 64), (2, 9, 92), (2, 17, 0), (3, 7, 127), (15, 2, 127),
                          (7, 24, 127), (16, 1, 127), (1, 12, 127)]:
            encode(dict(cmd="cc", ch=ch, cc=cc, v=v, confirm=True), state).apply(state)
        self.assertEqual(state["bus"]["MAIN"]["geq"][1]["db"], 0)
        self.assertEqual(state["ch"]["2"]["lowcut"], 234)
        self.assertEqual(state["ch"]["2"]["sends"], [None, None, None, -144])
        self.assertEqual(state["ch"]["3"]["level_db"], 10)
        self.assertEqual(state["ch"]["USB/BT"]["peq"][3]["hz"], 20000)
        self.assertEqual(state["fx"]["FX2"]["p2"], 1)
        self.assertEqual(state["settings"]["fx_mute"], 1)
        self.assertEqual(state["src"], "shadow")

    def test_firmware_11749_levels_and_unity(self):
        st = empty_state()
        for value,expected in [(0,-144),(26,-53.6),(58,-33.5),(82,-18.3),(92,-12),(111,-.1),(127,10)]:
            for cc in (7,14):
                write = encode(dict(cmd="cc",ch=1,cc=cc,v=value),st)
                self.assertEqual(list(write.changes.values()), [expected])
        for src,dest in [(0,15),(6,10),(3,12),(10,10),(12,12),(15,15)]:
            write = encode(dict(cmd="ble",op="send",id=dest,src=src,db=0),st)
            self.assertEqual(write.data[:-1],bytes([6,1,src,dest,191]))
            self.assertEqual(list(write.changes.values()), [0.0])

    def test_ble(self):
        state = parse_dump(dump_fixture())
        self.assertEqual((len(FADER), FADER[0], FADER[191], FADER[255]), (256, -144, 0, 10))
        commands = [
            ("phones", dict(db=0), "06 01 09 09 bf"),
            ("rename", dict(id=0, text="Mic"), "05 01 00 00 05 03 4d 69 63"),
            ("send", dict(src=12, id=11, db=-144), "06 01 0c 0b 00"),
            ("delay", dict(id=15, samples=4800), "4a 01 0f 00 00 12 c0"),
            ("setting", dict(sid=8, v=2), "25 01 08 01 02"),
            ("mute", dict(id=15, v=1), "08 01 0f 01"),
            ("lowcut", dict(id=2, hz=186, v=1), "04 01 02 01 00 ba"),
            ("peq", dict(id=4, band=0, hz=1000, q=0, db=0), "09 01 04 00 03 e8 00 7f"),
            ("geq", dict(id=11, band=8, hz=16000, q=1, db=15), "03 01 0b 08 3e 80 08 fe"),
            ("fx", dict(id=12, p1=100, p2=1, p3=0, bits=5), "11 01 0c 64 01 00 05"),
            ("fxpreset", dict(id=13, v=16), "31 01 0d 0f"),
            ("output", dict(id=15), "41 01 0f"),
            ("fxtempo", dict(bpm=300), "40 01 01 2c"),
            ("phantom", dict(id=1, v=1, confirm=True), "15 01 01 01"),
        ]
        for op, kwargs, data in commands:
            out = encode(dict(cmd="ble", op=op, **kwargs), state)
            self.assertEqual(out.data[:-1].hex(" "), data)
            self.assertEqual(sum(out.data[:-1]) & 255, out.data[-1])
            out.apply(state)
        self.assertEqual(state["fx"]["FX1"]["to_mon2"], 1)
        self.assertEqual(state["bus"]["FX1"]["returns"][1], -144)
        self.assertEqual(state["ch"]["1"]["icon"], 5)

    def test_dump_replaces_shadow_and_preserves_info(self):
        mixer = Mixer(arguments([]))
        mixer.state.update(dev={"fw": 11749}, snap_names=["Test"])
        devices = Devices(mixer)
        raw = packet(dump_fixture())
        devices.sent(encode(dict(cmd="ble", op="mute", id=15, v=0), mixer.state))
        devices.on_frame(raw)
        devices.on_frame(raw)
        self.assertEqual(mixer.state["src"], "dump")
        self.assertEqual(mixer.state["dev"]["fw"], 11749)
        self.assertEqual(mixer.state["snap_names"], ["Test"])
        self.assertEqual(mixer.state["bus"]["MAIN"]["mute"], 1)
        self.assertIn("MAIN mute", mixer.status["verify_error"])

    def test_audio_and_bridge(self):
        meters = silence()
        measure(struct.pack("<10i", -2**31, 2**30, *([0] * 8)), meters)
        self.assertEqual(meters[0]["clip"], 1)
        self.assertEqual(meters[1]["db"], -6)
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "status.json"
            file.write_text(json.dumps(dict(ts=10, capture="run", meters=meters,
                                            aes67=dict(state="sending"))))
            result, status = read_bridge(file, 10.01)
            self.assertEqual(result[0]["db"], 0)
            self.assertEqual(status["aes67"]["state"], "sending")
            with self.assertRaises(ValueError):
                read_bridge(file, 13)


async def until(ws, kind):
    while True:
        msg = await ws.receive_json(timeout=2)
        if msg["t"] == kind:
            return msg


class IntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def test_manual_dump_and_passive_fallback(self):
        mixer = Mixer(arguments([]))
        dev = mixer.devices = Devices(mixer)
        ws = AsyncMock()
        ws.closed=False
        dev.ble=object()
        await mixer.command(ws,dict(cmd="dump"))
        self.assertFalse(dev.pending)
        await mixer.command(ws,dict(cmd="dump",manual=True))
        self.assertEqual(dev.pending.popleft()[2].data,bytes.fromhex("4b 01 4c"))
        dev.ble=None
        dev.ble_status("idle")
        with self.assertRaisesRegex(ValueError,"蓝牙未连接"):
            await mixer.command(ws,dict(cmd="dump",manual=True))
        dev.on_frame(packet(dump_fixture()))
        self.assertEqual(mixer.status["read_source"],"dump")
        self.assertFalse(mixer.state_message()["status"]["read_expired"])

    async def test_stats_reset(self):
        from bridge.native import reset_request
        mixer = Mixer(arguments(["--demo"]))
        command = dict(cmd="reset_stats",worker_pid=123,since_ms=0)
        with self.assertRaises(ValueError):
            await mixer.reset_stats(command)
        with TemporaryDirectory() as tmp:
            mixer.args.demo=False
            mixer.args.bridge_status=str(Path(tmp)/"status.json")
            audio = dict(engine="native",state="running",worker_pid=123,
                         stats_window=dict(since_ms=0),rx_packets=1000)
            mixer.status["aes67"]=audio
            task = asyncio.create_task(mixer.reset_stats(command))
            await asyncio.sleep(0)
            path = Path(tmp)/"stats-reset"
            self.assertEqual(reset_request(path,124),0)
            token = reset_request(path,123)
            self.assertGreater(token,0)
            with self.assertRaises(ValueError):
                await mixer.reset_stats(command)
            audio["stats_window"]=dict(since_ms=token)
            await task
            self.assertFalse(path.exists())
            self.assertEqual(audio["rx_packets"],1000)
            with self.assertRaises(ValueError):
                await mixer.reset_stats(command)

    async def test_dante_routing(self):
        from bridge import dante_patch
        mixer = Mixer(arguments(["--demo"]))
        base = dante_patch.defaults()
        mapped = {"tx":[10,1,1,2,0,0,9,8,4,5],"out":[4,0,1,4]}
        command = dict(cmd="dante_patch", patch=mapped, confirm=True, base=base)
        mixer.patch_dante(command)
        self.assertEqual(mixer.status["dante_patch"],mapped)
        with self.assertRaisesRegex(ValueError,"其他控制端"):
            mixer.patch_dante(command)
        mixer.args.demo=False
        mixer.status.update(inferno_enabled=True,dante_patch=base,aes67=dict(mode="inferno-return"))
        with TemporaryDirectory() as tmp, patch.dict("os.environ",XDG_RUNTIME_DIR=tmp), \
                patch.object(dante_patch,"FILE",Path(tmp)/"cfg"/"dante.json"):
            with self.assertRaisesRegex(ValueError,"单独确认"):
                mixer.patch_dante(command)
            for bad in (None,{},dict(mapped,tx=[1]*9),dict(mapped,tx=[11]*10),
                        dict(mapped,out=[True]*4),dict(mapped,out=[-1]*4),dict(mapped,out=["3"]*4)):
                with self.assertRaises(ValueError):
                    mixer.patch_dante(dict(command,patch=bad,confirm_return=True))
            self.assertFalse(dante_patch.FILE.exists())
            mixer.patch_dante(dict(command,confirm_return=True))
            self.assertEqual(dante_patch.load(),mapped)
            self.assertEqual(len(list(dante_patch.FILE.parent.iterdir())),1)

    async def test_inferno_mode_guards(self):
        mixer = Mixer(arguments(["--demo"]))
        mixer.status.update(audio_iface="eno1",audio_clock="software",dump_ts=time.time())
        d = dict(mode="inferno-return",confirm=True)
        with TemporaryDirectory() as tmp, patch.dict("os.environ",XDG_RUNTIME_DIR=tmp), \
                patch("server.hardware.run_cmd",new_callable=AsyncMock) as run:
            with self.assertRaises(ValueError):
                await mixer.switch_audio(d)
            mixer.status.update(inferno_enabled=True)
            with self.assertRaisesRegex(ValueError, "单独确认"):
                await mixer.switch_audio(d)
            mixer.status["audio_iface"]="eth0"
            with self.assertRaises(ValueError):
                await mixer.switch_audio(dict(d,confirm_return=True))
            mixer.status["audio_iface"]="eno1"
            mixer.status["dump_ts"]=0
            with self.assertRaises(ValueError):
                await mixer.switch_audio(dict(d,mode="inferno"))
            run.assert_not_awaited()
            mixer.status["dump_ts"]=time.time()
            for mode in ("inferno", "inferno-return"):
                await mixer.switch_audio(dict(d,mode=mode,confirm_return=mode=="inferno-return"))
                self.assertEqual((Path(tmp)/"flow8-mode.env").read_text().strip(),
                                 f'FLOW8_AUDIO="{mode} --iface eno1"')

    async def test_midi_frame_without_next_line(self):
        mixer = Mixer(arguments([]))
        dev = Devices(mixer)
        stream = asyncio.StreamReader()
        task = asyncio.create_task(dev.read_midi(stream))
        try:
            data = packet(dump_fixture())
            text = b"\n" + data.hex().upper().encode()
            for part in (text[:4], text[4:2050], text[2050:-1], text[-1:]):
                stream.feed_data(part)
                await asyncio.sleep(0)
            # No following message, newline, or EOF to unblock the parser.
            self.assertFalse(task.done())
            self.assertEqual(mixer.state["src"], "dump")
            self.assertEqual(mixer.status["midi_rx"], len(data))
            stream.feed_data(text + text)
            await asyncio.sleep(0)
            self.assertEqual(len(mixer.history), 3)
        finally:
            stream.feed_eof()
            await task

    async def test_cc_during_dump(self):
        mixer = Mixer(arguments([]))
        dev = Devices(mixer)
        frame = packet(dump_fixture())
        dev.on_frame(frame)
        old = mixer.state["ch"]["1"]["peq"][0]["db"]
        dev.dump_started = 0
        dev.sent(encode(dict(cmd="cc",ch=1,cc=1,v=97),mixer.state))
        dev.on_frame(frame)
        self.assertEqual(mixer.state["src"], "shadow")
        self.assertNotEqual(mixer.state["ch"]["1"]["peq"][0]["db"],old)
        dev.on_frame(frame)
        self.assertEqual(mixer.state["src"], "dump")
        self.assertEqual(mixer.state["ch"]["1"]["peq"][0]["db"],old)

    async def test_audio_controls(self):
        mixer = Mixer(arguments(["--demo"]))
        with self.assertRaises(ValueError):
            await mixer.switch_audio(dict(mode="network-test",confirm=True))
        mixer.status.update(audio_iface="eth0",audio_clock="software")
        for d in [dict(mode="loopback"),dict(mode="unknown",confirm=True),
                  dict(mode="network-test",confirm=True),dict(mode="run",confirm=True)]:
            with self.assertRaises(ValueError):
                await mixer.switch_audio(d)

    async def connect(self, password=None):
        app = create_app(arguments(["--demo"]), password)
        client = TestClient(TestServer(app))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        return client

    async def test_demo(self):
        client = await self.connect()
        self.assertEqual((await client.get("/")).status, 200)
        for path in ("/flow8d.py", "/HANDOVER.md", "/docs/MANUAL.md", "/web/../flow8d.py"):
            self.assertEqual((await client.get(path)).status, 404)
        ws = await client.ws_connect("/ws")
        first = await until(ws, "state")
        self.assertTrue(first["status"]["demo"])
        self.assertEqual(len((await until(ws, "m"))["m"]), 10)
        await ws.send_json(dict(cmd="pc", ch=16, v=16, rid=1))
        self.assertEqual((await until(ws, "error"))["rid"], 1)
        await ws.send_json(dict(cmd="ble", op="rename", id=0, text="Vocal", rid=2))
        self.assertEqual((await until(ws, "ack"))["rid"], 2)
        self.assertEqual((await until(ws, "state"))["state"]["ch"]["1"]["name"], "Vocal")
        await ws.close()
        ws2 = await client.ws_connect("/ws")
        self.assertEqual((await until(ws2, "state"))["state"]["ch"]["1"]["name"], "Vocal")
        await ws2.send_json(dict(cmd="ble_disconnect"))
        self.assertEqual((await until(ws2, "state"))["status"]["ble"], "idle")
        await ws2.send_json(dict(cmd="ble", op="mute", id=15, v=1))
        self.assertIn("蓝牙", (await until(ws2, "error"))["error"])
        await ws2.send_json(dict(cmd="cc", ch=1, cc=7, v=0))
        self.assertEqual((await until(ws2, "state"))["state"]["ch"]["1"]["level_db"], -144)
        await ws2.close()

    async def test_security(self):
        with self.assertRaises(ValueError):
            create_app(arguments(["--host", "0.0.0.0"]))
        client = await self.connect("example")
        response = await client.get("/")
        self.assertEqual(response.url.path,"/login")
        self.assertNotIn("WWW-Authenticate", response.headers)
        self.assertIn('href="/favicon.ico?v=1"', await response.text())
        icon = await client.get("/favicon.ico?v=1")
        self.assertEqual(icon.status, 200)
        self.assertTrue(icon.content_type.startswith("image/"))
        self.assertEqual((await icon.read())[:6], b"\x00\x00\x01\x00\x04\x00")
        self.assertEqual((await client.get("/web/app.js")).status, 401)
        bad = await client.post("/login", data=dict(username="flow8",password="wrong"))
        self.assertEqual(bad.status,401)
        self.assertNotIn("WWW-Authenticate",bad.headers)
        headers = {"Authorization": "Basic Zmxvdzg6ZXhhbXBsZQ=="}
        self.assertEqual((await client.get("/", headers=headers)).status, 200)
        with self.assertRaises(aiohttp.WSServerHandshakeError):
            await client.ws_connect("/ws")
        with self.assertRaises(aiohttp.WSServerHandshakeError):
            await client.ws_connect("/ws", headers=headers, origin="https://another.invalid")
        ws = await client.ws_connect("/ws", headers=headers)
        self.assertIn("state", await until(ws, "state"))
        await ws.close()

    async def test_login(self):
        client = await self.connect("example")
        data = dict(username="flow8", password="example")
        res = await client.post(
            "/login",data=data,headers={"Origin":"https://another.invalid"})
        self.assertEqual(res.status,403)
        res = await client.post("/login",data=data)
        self.assertEqual(res.url.path,"/")
        self.assertIn('href="/favicon.ico?v=1"', await res.text())
        self.assertIn("HttpOnly",res.history[0].headers["Set-Cookie"])
        ws = await client.ws_connect("/ws")
        self.assertIn("state",await until(ws,"state"))
        await client.post("/logout")
        self.assertEqual((await client.get("/")).url.path,"/login")
        await ws.close()
        with self.assertRaises(aiohttp.WSServerHandshakeError):
            await client.ws_connect("/ws")

    async def test_hw_batch_mock(self):
        mixer = Mixer(arguments([]))
        dev = Devices(mixer)
        ws = AsyncMock()
        ws.closed = False
        commands = [dict(cmd="cc", ch=1, cc=7, v=v, rid=v) for v in (0, 64, 127)]
        for d in commands:
            dev.enqueue(ws, d, encode(d, mixer.state))
        with patch("server.hardware.run_cmd", new_callable=AsyncMock) as run:
            task = asyncio.create_task(dev.transmit())
            await asyncio.sleep(.1)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            run.assert_awaited_once_with("amidi", "-p", mixer.args.midi, "-S", "b0 07 7f")
        self.assertEqual(mixer.state["ch"]["1"]["level_db"], 10)
        self.assertEqual(ws.send_json.await_count, 3)

    async def test_bridge_never_falls_back(self):
        args = arguments(["--bridge-status", "MISSING-status-file.json"])
        app = create_app(args)
        client = TestClient(TestServer(app))
        with patch("server.audio.alsa_capture", new_callable=AsyncMock) as alsa, \
             patch("server.hardware.Devices.start", return_value=[]):
            await client.start_server()
            try:
                ws = await client.ws_connect("/ws")
                update = await until(ws, "m")
                self.assertFalse(update["s"]["demo"])
                self.assertEqual(update["s"]["aes67"]["state"], "offline")
                await ws.send_json(dict(cmd="ble", op="setting", sid=7, v=1))
                self.assertIn("Recording", (await until(ws, "error"))["error"])
                alsa.assert_not_called()
                await ws.close()
            finally:
                await client.close()
