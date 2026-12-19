"""No access to the Dante LAN. Exercise packet and HTTP paths in isolation."""
import socket
import struct
import threading
import unittest
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

from flow8d import arguments
from server import arc
from server.app import create_app
from server.network_routes import NetworkRoutes, demo_devices, plan


def payload():
    return dict(receiver="Yamaha-DM3", ip="192.0.2.2", confirm=True, changes=[
        dict(rx=1, base=["FLOW8-Inferno", "TX 1"], source=None),
        dict(rx=2, base=["Laptop", "02"], source=["FLOW8-Inferno", "TX 4"])])


class Routing(unittest.TestCase):
    def test_conflicts(self):
        for edit in [dict(rx=100), dict(base=None), dict(source=["Unknown", "TX 2"]),
                     dict(source=["Yamaha-DM3", "02"]), dict(source=["FLOW8-Inferno","TX 42"]),
                     dict(rx=True), dict(rx=1)]:
            body = payload()
            body["changes"][1].update(edit)
            with self.assertRaises(arc.RouteError):
                plan(demo_devices(), body)
        with self.assertRaises(arc.RouteError):
            plan(demo_devices(), dict(payload(), ip="127.0.0.1"))

    def test_loopback_packets(self):
        # Fake endpoint bound only to the test host, on a free port.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.settimeout(2)
            packets = []
            def respond():
                for _ in range(3):
                    p, address = listener.recvfrom(1024)
                    packets.append(p)
                    code = int.from_bytes(p[6:8], 'big')
                    reply = b''
                    if code == 0x3000:
                        reply = bytes.fromhex("01010001000600000020002500290101000900000000")+b"TX 4\0Mix\0RX 1\0"
                    listener.sendto(p[:2]+struct.pack("!H",10+len(reply))+p[4:8]+b"\x00\x01"+reply,address)
            thread = threading.Thread(target=respond,daemon=True)
            thread.start()
            original = socket.socket.connect
            def local_only(sock, address):
                self.assertEqual(address, ("127.0.0.1",4440))
                return original(sock, listener.getsockname())
            pair = ("127.0.0.1",)*2
            with patch.object(socket.socket, "connect", local_only):
                arc.request(*pair,*arc.subscription(1,["Mix","TX 4"]))
                channel = arc.channels(*pair,arc.RX,1)[1]
                arc.request(*pair,*arc.subscription(1,None))
            thread.join(2)
            self.assertEqual(channel, dict(id=1, label="RX 1", source=["Mix","TX 4"], status=9))
            self.assertEqual(packets[0][6:18].hex(),"301000000201000100340039")
            self.assertEqual(packets[0][52:],b"TX 4\0Mix\0")
            self.assertEqual(packets[2][6:].hex(),"30140000000100000001")

    def test_ack_without_readback(self):
        service = NetworkRoutes("test")
        snap = dict(devices=demo_devices(), errors=[], demo=False)
        service.peers["192.0.2.2"] = "192.0.2.1"
        rx = {r["id"]:r for r in snap["devices"][1]["rx"]}
        with patch.object(service, "snapshot",return_value=snap), patch.object(arc, "request") as write, \
                patch.object(arc, "channels",return_value=rx),patch("server.network_routes.time.sleep"):
            result = service.apply(payload())
            self.assertEqual(write.call_count,2)
            self.assertEqual(result["verified"],[])
            self.assertTrue(result["warnings"])

    def test_discovery_scope(self):
        ips = b'[{"addr_info":[{"family":"inet","local":"169.254.1.2","prefixlen":16}]}]'
        rows = "\n".join(f"=;{nic};IPv4;Desk;_netaudio-arc._udp;local;desk.local;{ip};4440;"
                          for nic,ip in [("eno1","169.254.1.7"),("wifi","169.254.1.8"),("eno1","10.2.3.4")])
        with patch("subprocess.check_output",side_effect=[ips,rows]):
            self.assertEqual(arc.discover("eno1"),{"169.254.1.7":"169.254.1.2"})


class Web(unittest.IsolatedAsyncioTestCase):
    async def test_routes(self):
        async with TestClient(TestServer(create_app(arguments(["--demo"])))) as client:
            url = "/network-routes"
            origin = {"Origin":str(client.make_url("/")).rstrip("/")}
            bad = await client.post(url,json=payload(),headers={"Origin":"https://other.invalid"})
            self.assertEqual(bad.status,403)
            resp = await client.post(url,json=payload(),headers=origin)
            self.assertEqual((await resp.json())["verified"],[1,2])
            stale = await client.post(url,json=payload(),headers=origin)
            self.assertEqual(stale.status,409)
            snap = await (await client.get(url)).json()
            self.assertEqual(snap["devices"][1]["rx"][1]["source"],["FLOW8-Inferno","TX 4"])
