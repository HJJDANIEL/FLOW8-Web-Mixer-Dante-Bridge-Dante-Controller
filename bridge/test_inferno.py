import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import struct
from unittest.mock import patch,Mock

if __package__:
    from . import inferno as inf
else:
    import inferno as inf


class InfernoTest(unittest.TestCase):
    def test_modes(self):
        for mode in inf.MODES:
            a=inf.audio.arguments([mode,"--iface","eno1"])
            self.assertEqual(a.streams,[])
            self.assertEqual(a.clock,"virtual")
            for args in (["--iface","enx00e04c6800f7"],["--iface","eno1","--extra","239.69.8.2"]):
                with redirect_stderr(StringIO()),self.assertRaises(SystemExit):
                    inf.audio.arguments([mode,*args])

    def test_clock_no_steering(self):
        conf=inf.clock_config("eno1", Path("/tmp/example"))
        for flag in ['priority1 = 251','slave-only = true','virtual-system-clock = true',
                     'virtual-system-clock-base = "monotonic_raw"','hardware-clock = "none"',
                     'protocol-version = "PTPv1"','interface = "eno1"']:
            self.assertIn(flag,conf)

    def test_clock_freshness(self):
        clock=object.__new__(inf.Clock)
        clock.root=Path("/tmp")
        clock.proc=Mock()
        clock.proc.poll.return_value=None
        clock.socket=Mock()
        clock.last=clock.requested=clock.good=0
        packet=struct.pack("=2sHHHqqqd",b"VC",1,0,1,4,0,0,0.)
        clock.socket.recv.side_effect=[packet]+[BlockingIOError()]*7
        with patch.object(inf,"observation",return_value="Slave") as observe, \
             patch.object(inf.time,"monotonic",return_value=100.) as now:
            self.assertEqual([clock.status()[0] for _ in range(3)],[False,False,True])
            observe.return_value="Listening"
            self.assertFalse(clock.status()[0])
            observe.return_value="Slave"
            now.return_value=104.
            self.assertFalse(clock.status()[0])
            self.assertEqual(clock.good,0)

    def test_matrix(self):
        mapping={"tx":[10,0,0,0,0,0,0,1,0,1],"out":[0,4,1,1]}
        self.assertEqual(len(inf.routes(False,mapping)),2)
        tx, meter, ret=inf.routes(True,mapping)
        with patch.object(inf.pw,"ports",side_effect=([*range(11,21)],[*range(21,31)])):
            self.assertEqual(inf.pairs([], *tx),[(20,21),(11,28),(11,30)])
        with patch.object(inf.pw,"ports",side_effect=([101,102,103,104],[1,2,3,4])):
            self.assertEqual(inf.pairs([], *ret),[(104,2),(101,3),(101,4)])
        self.assertEqual(meter,(inf.RX,4,inf.RX_METER,4))

    def test_routes(self):
        self.assertEqual(inf.routes(),[(inf.pw.INPUT,10,inf.TX,10,[1,2,3,4,5,6,7,8,0,0]),(inf.RX,4,inf.RX_METER,4)])
        self.assertEqual(inf.routes(True)[-1],(inf.RX,4,inf.RETURN,4,[0,0,0,0]))
        self.assertEqual(inf.adapter(inf.TX,"inferno",10,False)["audio.position"],inf.pw.aux(10))
        self.assertEqual(inf.adapter(inf.RX,"inferno",4,True)["factory.name"],"api.alsa.pcm.source")
        self.assertNotIn("api.alsa.pcm.card",inf.adapter(inf.RETURN,"hw:F8,0",4,False,None))
        buf=struct.pack("<4i",0,2**30,0,2**29)*2400
        self.assertEqual([m["db"] for m in inf.audio.levels(buf,inf.audio.silence()[:4])],[-90,-6,-90,-12])
