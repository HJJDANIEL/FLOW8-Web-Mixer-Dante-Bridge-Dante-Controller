"""Offline contract tests. Run python -B -m unittest discover -s bridge."""

from array import array
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
import re
import struct
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import aes67, pipewire_graph as pw
else:
    import aes67
    import pipewire_graph as pw


def decode(config):
    parts = re.split(r"^(context\.[a-z-]+) = ", config, flags=re.M)
    return dict(zip(parts[1::2], map(json.loads, parts[2::2])))


def plan(*extra):
    return aes67.arguments(["plan", "--ip", "192.0.2.3", "--iface", "eth0", *extra])


def fake_graph(streams):
    result = []
    for i, dest in enumerate([{"name": pw.INPUT, "channels": 10}, *streams, {"name": pw.DRIVER, "channels": 0}]):
        result.append({"type": "PipeWire:Interface:Node", "id": i, "info": {
            "props": {"node.name": dest["name"]}, "state": "running"}})
        for n in reversed(range(dest["channels"])):
            props = {"port.id": n, "node.id": i, "audio.channel": f"AUX{n}",
                     "port.direction": "out" if i == 0 else "in"}
            result.append({"type": "PipeWire:Interface:Port", "id": 100 * (i + 1) + n,
                           "info": {"props": props}})
    return result


class Tests(unittest.TestCase):
    def test_loopback_uses_local_clock(self):
        a = aes67.arguments(["loopback"])
        self.assertEqual(a.iface, "lo")
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            aes67.arguments(["loopback", "--iface", "eth0"])
        cfg = decode(pw.sender_config(a.iface, "127.0.0.1", a.clock, a.streams, synced=False))
        modules = cfg["context.modules"]
        sink = next(m["args"] for m in modules if m["name"].endswith("rtp-sink"))
        self.assertEqual(sink["sess.ts-refclk"], "local")
        self.assertFalse(sink["stream.props"]["rtp.fetch-ts-refclk"])
        self.assertNotIn("ptp.management-socket", str(cfg))

    def test_capture_state(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "proc/asound").mkdir(parents=True)
            (root / "proc/asound/card1").mkdir()
            (root / "dev/snd").mkdir(parents=True)
            self.assertEqual(aes67.capture_state("hw:F8,0", root)[:2], (False, False))
            (root / "proc/asound/cards").write_text(
                " 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n"
                " 1 [F8             ]: USB-Audio - FLOW 8\n", encoding="utf-8")
            self.assertEqual(aes67.capture_state("hw:F8,0", root)[:2], (False, False))
            (root / "dev/snd/pcmC1D0c").write_text("", encoding="utf-8")
            stream = root / "proc/asound/card1/stream0"
            stream.write_text("Playback:\n  Status: Stop\n\nCapture:\n  Status: Running\n", encoding="utf-8")
            self.assertEqual(aes67.capture_state("hw:F8,0", root), (True, True, ""))
            stream.write_text("Playback:\n  Status: Running\n\nCapture:\n  Status: Stop\n", encoding="utf-8")
            self.assertEqual(aes67.capture_state("hw:F8,0", root)[:2], (True, False))
            stream.unlink()
            self.assertEqual(aes67.capture_state("hw:F8,0", root)[:2], (True, True))
            self.assertEqual(aes67.capture_state("bad", root)[:2], (False, False))

    def test_private_server(self):
        cfg = decode(pw.server_config("hw:FLOW8,0"))
        self.assertIn("api.alsa.*", cfg["context.spa-libs"])
        self.assertEqual(cfg["context.properties"]["default.clock.quantum"], pw.QUANTUM)
        self.assertEqual(pw.QUANTUM % 48, 0)
        src = cfg["context.objects"][0]["args"]
        self.assertEqual(src["audio.channels"], 10)
        self.assertEqual(src["api.alsa.path"], "hw:FLOW8,0")
        self.assertFalse(src["resample.disable"])

    def test_rtps(self):
        for options in [[], ["--clock", "software", "--extra", "239.69.8.2"]]:
            a = plan(*options)
            cfg = decode(pw.sender_config(a.iface, a.ip, a.clock, a.streams))
            driver = cfg["context.objects"][0]["args"]
            self.assertEqual(driver.get("clock.id"), "tai" if options else None)
            self.assertEqual(driver.get("clock.interface"), None if options else "eth0")
            modules = cfg["context.modules"]
            sinks = [m["args"] for m in modules if m["name"].endswith("rtp-sink")]
            self.assertEqual(len(sinks), 2 if options else 1)
            for i, sink in enumerate(sinks):
                self.assertEqual(sink["destination.port"], 5004)
                self.assertEqual(sink["audio.channels"], 2 if i else 8)
                self.assertEqual(sink["audio.format"], "S24BE")
                self.assertEqual(sink["sess.min-ptime"], 1)
                self.assertEqual(sink["sess.max-ptime"], 1)
                self.assertEqual(sink["stream.props"]["node.group"], driver["node.group"])
            sap = next(m["args"] for m in modules if m["name"].endswith("rtp-sap"))
            self.assertEqual((sap["sap.ip"], sap["sap.port"]), ("239.255.255.255", 9875))
            self.assertNotIn("create-stream", str(sap))

    def test_refuse_misconfiguration(self):
        for args in [("--extra", "239.69.8.1"), ("--group", "224.0.0.4"),
                     ("--card", "bad"), ("--iface", "a b"), ("--ip", "0.0.0.0")]:
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                plan(*args)

    @patch("aes67.shutil.which", return_value="available")
    @patch("aes67.read")
    def test_no_automatic_software_fallback(self, read, _):
        read.side_effect = [
            "Linked with libpipewire 1.6.0",
            '[{"flags":["UP","LOWER_UP","MULTICAST"],"addr_info":[{"family":"inet","local":"192.0.2.3"}]}]',
            '[{"dev":"eth0"}]', '[{"dev":"eth0"}]', "PTP Hardware Clock: none"]
        with self.assertRaisesRegex(RuntimeError, "PHC"):
            aes67.preflight(plan())

    @patch("aes67.read")
    def test_disconnected_audio_nic(self, read):
        a = aes67.arguments(["network-test", "--iface", "eno1"])
        offline = '[{"flags":["UP","MULTICAST"],"addr_info":[]}]'
        online = '[{"flags":["UP","MULTICAST","LOWER_UP"],"addr_info":[{"family":"inet","local":"192.0.2.3"}]}]'
        read.side_effect = [offline, online, '[{"dev":"mgmt"}]', online, '[{"dev":"eno1"}]', '[{"dev":"eno1"}]', offline]
        self.assertIn("等待 eno1", aes67.network_wait(a, None))
        self.assertIsNone(a.ip)
        self.assertIn("组播路由", aes67.network_wait(a, None))
        self.assertIsNone(a.ip)
        self.assertEqual(aes67.network_wait(a, None), "")
        self.assertEqual(a.ip,"192.0.2.3")
        self.assertIn("等待 eno1", aes67.network_wait(a, None))
        self.assertIsNone(a.ip)
        self.assertEqual(a.mode, "network-test")

    def test_ptp(self):
        data = """portState SLAVE
            timestamping             HARDWARE
            interface                eth0
            gmPresent                true
        """
        self.assertEqual(aes67.parse_clock(data, "eth0", "phc"), ("SLAVE", ""))
        for text, iface, clock in [(data, "eth1", "phc"), (data, "eth0", "software"),
                                   (data.replace("SLAVE", "MASTER"), "eth0", "phc"),
                                   (data.replace("true", "false"), "eth0", "phc")]:
            self.assertTrue(aes67.parse_clock(text, iface, clock)[1])

    def test_routing_and_missing_link(self):
        streams = plan("--extra", "239.69.8.2").streams
        g = fake_graph(streams)
        pairs = pw.patch(g, streams)
        self.assertEqual(pairs, [(100 + i, 200 + i) for i in range(8)] + [(108, 300), (109, 301)])
        g.extend({"type": "PipeWire:Interface:Link", "info": {
            "output-port-id": src, "input-port-id": dst, "state": "active"}} for src, dst in pairs)
        pw.verify(g, streams)
        g[-1]["info"]["state"] = "paused"
        with self.assertRaises(RuntimeError):
            pw.verify(g, streams)
        g[1]["info"]["props"]["audio.channel"] = "FL"
        with self.assertRaises(RuntimeError):
            pw.patch(g, streams)

    def test_levels_and_contract(self):
        prev = aes67.silence()
        block = array("i", [-(2**31), 2**30] + [0]*8).tobytes() * 2400
        self.assertEqual(len(block), aes67.BLOCK)
        levels = aes67.levels(block, prev)
        self.assertEqual(levels[0]["clip"], 1)
        self.assertEqual(levels[1]["db"], -6.0)
        self.assertEqual(levels[2]["db"], -90.)
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as d:
            status = aes67.Status(plan(), Path(d))
            status.write(levels)
            data = json.loads(status.path.read_text(encoding="utf-8"))
            self.assertEqual(data["capture"], "run")
            self.assertEqual(len(data["meters"]), 10)
            self.assertEqual(data["aes67"]["state"], "waiting")
            self.assertIsNone(data["xruns"])
            self.assertFalse((Path(d) / "status.tmp").exists())

    def test_sap_and_rtp_loopback_evidence(self):
        a = plan()
        probe = aes67.Probe(a.streams, a.ip)
        sap = b"\x20" + b"\0"*7 + b"application/sdp\0" + (
            "v=0\ns=FLOW8-1-8\nc=IN IP4 239.69.8.1/1\nt=0 0\nm=audio 5004 RTP/AVP 127\n"
            "a=rtpmap:127 L24/48000/8\na=ptime:1\na=ts-refclk:ptp=traceable\na=mediaclk:direct=0\n"
        ).encode()
        stream = a.streams[0]
        self.assertFalse(aes67.matches_sap(sap.replace(b"L24", b"L16"), stream))
        self.assertFalse(aes67.matches_sap(sap.replace(b"/8\n", b"/2\n"), stream))
        self.assertFalse(aes67.matches_sap(sap.replace(b"ptime:1", b"ptime:2"), stream))
        self.assertFalse(aes67.matches_sap(b"\x24" + sap[1:], stream))

        def rtp(seq, ts):
            return struct.pack("!BBHII", 128, 127, seq, ts, 42) + bytes(48*3*8)

        probe.receive(stream, rtp(65534, 0), 1)
        probe.receive(stream, rtp(65535, 2**32 - 48), 2)
        self.assertIn("RTP", probe.waiting(2))
        probe.receive(stream, rtp(0, 0), 2.001)
        self.assertIn("SAP", probe.waiting(2.001))
        probe.receive({"port": 9875}, sap, 2.1)
        self.assertEqual(probe.waiting(2.11), "")
        self.assertIn("RTP", probe.waiting(4))


if __name__ == "__main__":
    unittest.main()
