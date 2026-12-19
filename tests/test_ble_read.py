import unittest
from server.ble_read import Parts, decode, FADER, METERS
from server.app import Mixer
from server.hardware import Devices
from flow8d import arguments


def packets():
    data = bytearray()
    for i in range(7):
        r = bytearray(27)
        r[0]=r[23]=i
        r[1:7]=bytes.fromhex("4f 8c 59 00 c1 7f")
        r[7:11]=bytes([127,254,0,127])
        r[11:13]=bytes.fromhex("03 e8")
        r[19:23]=bytes([0,6,8,102])
        r[24:27]=bytes([1,44,i])
        data += r + b"X"*i
    for dest in (15,10,11,12,13):
        record = bytearray(52 if dest in (10,11,15) else 17)
        record[0], record[2], record[5] = dest,191,96
        if dest in (12,13):
            record[1]=10
            record[4:9]=bytes([57,1,0,6,109])
            record[15:]=bytes([0,191])
        else:
            record[4]=120
            record[48:]=bytes.fromhex("00 00 12 c0")
        data += record
    data += bytes.fromhex("bf e0 10 00 3f 0f 00 02 1f")
    for i in range(4):
        body = bytes((56,4,42,i))+data[123*i:123*(i+1)]
        yield body+bytes([sum(body)%256])


class TestBLE(unittest.TestCase):
    def test_sequence(self):
        p = Parts()
        a,b,c,d = packets()
        for frame in (a,c,b,b,c):
            self.assertIsNone(p.feed(frame))
        state = p.feed(d)
        self.assertEqual(state["src"],"ble")
        self.assertEqual(state["bus"]["MAIN"]["level_db"],0)
        self.assertEqual(state["ch"]["1"]["sends"],[round(FADER[i],2) for i in (96,96,109,109)])
        self.assertEqual(state["phones_db"],0)
        self.assertIsNone(p.feed(d))
        self.assertEqual(sum(METERS[:-1])%256,METERS[-1])

    def test_bad(self):
        a,b,c,d = packets()
        for broken in (b[:-1]+bytes([b[-1]^1]), bytes([56,4,43,1,0,104])):
            p = Parts()
            for frame in (a,broken,c,d):
                self.assertIsNone(p.feed(frame))
        with self.assertRaises(ValueError):
            decode(bytes(426))

    def test_complete_state_without_midi(self):
        state = decode(b"".join(x[4:-1] for x in packets()))
        ch=state["ch"]["1"]
        self.assertEqual([ch[k] for k in ("mute","solo","phase","phantom","gain","comp","lowcut","icon")],
                         [1,1,1,1,10,.35,193,300])
        self.assertEqual(ch["peq"][0],dict(db=0,hz=1000,q=0))
        self.assertEqual([b["q"] for b in ch["peq"]],[0,.8,1,11])
        self.assertEqual(state["ch"]["USB/BT"]["name"],"XXXXXX")
        self.assertEqual(state["bus"]["MON1"]["delay_ms"],100)
        self.assertEqual(state["bus"]["FX1"]["returns"],[-144,0])
        self.assertEqual(state["fx"]["FX2"],dict(p1=57,p2=1,p3=0,preset=7,to_main=1,to_mon1=0,to_mon2=1))
        self.assertEqual([state["settings"][k] for k in ("mon_src","mon_link","usb_mode","ch56_usb","mon_tap","fx_bpm")],
                         [2,1,0,1,1,63])
        mixer=Mixer(arguments([]))
        dev=Devices(mixer)
        mixer.state.update(dev={"fw":11749},snap_names=["first"])
        mixer.receive_state(state)
        self.assertEqual(mixer.status["read_source"],"ble")
        self.assertEqual(mixer.state["dev"]["fw"],11749)
        self.assertEqual(len(mixer.history),0)
        dev.ble_status("idle")
        self.assertEqual(mixer.status["dump_ts"],0)
