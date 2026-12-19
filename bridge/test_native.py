import unittest
from contextlib import redirect_stderr
from io import StringIO

if __package__:
    from . import native
else:
    import native


class Native(unittest.TestCase):
    def test_only_explicit_flow8(self):
        args = native.audio.arguments
        self.assertFalse(args(["inferno","--iface","eno1"]).native)
        self.assertTrue(args(["inferno","--card","hw:F8,0","--iface","eno1","--native"]).native)
        for mode, card in [("meters","hw:F8,0"), ("inferno","hw:1,0")]:
            with self.assertRaises(SystemExit), redirect_stderr(StringIO()):
                args([mode,"--card",card,"--iface","eno1","--native"])

    def test_route_encoding(self):
        patch = dict(tx=[10,0,8,7,6,5,4,3,2,1],out=[1,0,4,2])
        word, line = native.encode(patch)
        self.assertEqual(word,0x2401123456780a)
        self.assertEqual(line,b"10 0 8 7 6 5 4 3 2 1 1 0 4 2\n")
        with self.assertRaises(ValueError):
            native.encode(dict(patch,out=[0,1,2,5]))

    def test_meter_packet(self):
        previous=native.audio.silence()+native.audio.silence()[:4]
        raw=b"238 4800 0 -120 [1073741824,0,0,0,0,0,0,0,0,0,2147483648,0,0,0]"
        word,frames,late,ppm,waited,gaps,meters,tx=native.parse(raw,previous)
        self.assertTrue(all(v is None for v in tx.values()))
        self.assertEqual((waited,gaps),(None,None))
        new=raw.replace(b"-120 [",b"-120 15 2 [")
        self.assertEqual(native.parse(new,previous)[4:6],(15,2))
        for fields, expected in [(b"60 1 0", (60,1,0)), (b"0 0 -1", (None,0,None)),
                                 (b"60 0 24", (60,0,24))]:
            actual=native.parse(new.replace(b"2 [",b"2 "+fields+b" ["),previous)[-1]
            self.assertEqual(actual,dict(zip(("tx_max_fpp","tx_short_packets","tx_min_ready"),expected)))
        for fields in (b"257 0 0", b"60 -1 2", b"60 0 -2", b"60 0"):
            with self.assertRaises(ValueError):
                native.parse(new.replace(b"2 [",b"2 "+fields+b" ["),previous)
        with self.assertRaises(ValueError):
            native.parse(new.replace(b"15 2",b"15 -1"),previous)
        self.assertEqual((word,frames,late,ppm),(238,4800,0,-120))
        self.assertEqual(meters[0]["db"],-6)
        self.assertEqual(meters[10]["clip"],1)
        with self.assertRaises(ValueError):
            native.parse(b"1 2 0 0 []",previous)

    def test_worker_restarts(self):
        self.assertEqual(native.previous_run({}),0)
        self.assertEqual(native.previous_run(dict(native_frames=0,native_restarts=2)),2)
        self.assertEqual(native.previous_run(dict(native_frames=4800,native_restarts=2)),3)

    def test_stats_window(self):
        prev = native.audio.silence()+native.audio.silence()[:4]
        def report(window):
            raw = b"1 120 0 0 0 2 32 3 4 100 3600 96 48 1 2 6 54 "
            return native.parse(raw+window+b" ["+b"0,"*13+b"0]",prev)[-1]
        first = report(b"123 0 0 0 0 0 0 0 -1 0")
        self.assertEqual(first["rx_packets"],100)
        self.assertEqual(first["tx_min_ready"],4)
        self.assertIsNone(first["stats_window"]["tx_min_ready"])
        self.assertIsNone(first["stats_window"]["rx_peak_ms"])
        new = report(b"123 4 96 48 24 0 0 0 18 0")
        self.assertEqual(new["stats_window"], dict(since_ms=123,rx_packets=4,rx_avg_ms=.5,
            rx_peak_ms=1,rx_p99_ms=.5,rx_late_packets=0,rx_gap_blocks=0,
            tx_short_packets=0,tx_min_ready=18,usb_recoveries=0))
        self.assertEqual(new["usb_out_ms"],1.125)
        current=report(b"123 4 96 48 24 0 0 0 18 0 42 2 144 96 96 1")
        self.assertEqual(current["interval"],dict(seq=42,packets=2,avg=1.5,peak=2,p99=2))
        self.assertEqual(current["capture_recoveries"],1)
        idle=report(b"123 4 96 48 24 0 0 0 18 0 43 0 0 0 0 1")
        self.assertIsNone(idle["interval"]["avg"])

    def test_packet_and_queue_units(self):
        prev = native.audio.silence()+native.audio.silence()[:4]
        def report(values):
            return native.parse(b"1 120 0 0 0 0 32 0 14 "+values+b" ["+b"0,"*13+b"0]",prev)[-1]
        empty = report(b"0 0 0 0 0 0 0 -1")
        self.assertIsNone(empty["rx_avg_ms"])
        self.assertIsNone(empty["usb_out_ms"])
        stats = report(b"100 3600 96 48 1 2 6 54")
        self.assertEqual([stats[k] for k in ("rx_avg_ms","rx_peak_ms","rx_p99_ms",
            "rx_late_packets","usb_recoveries","usb_in_ms","usb_out_ms")],[.75,2,1,1,2,.125,1.125])
