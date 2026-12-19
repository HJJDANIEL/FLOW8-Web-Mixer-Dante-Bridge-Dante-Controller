"""FLOW 8 BLE status. Never infer a mixer control from an unverified bit."""
import time
from .protocol import FADER, LABEL, INPUTS, empty_state

MIX = bytes.fromhex("37 01 38")
_request = bytes.fromhex("21 01 08 40 41 42 43 c4 c5 c6 cf") + bytes(7)
METERS = _request + bytes([sum(_request) & 255])


def eq(data, count):
    bands = []
    for k in range(count):
        freq = count + 2*k
        code = data[3*count+k]
        q = 0 if not code else (code+2)/10 if code <= 101 else code-91
        bands.append(dict(db=round((data[k]-127)*15/127,1),
                          hz=int.from_bytes(data[freq:freq+2],"big"), q=q))
    return bands


def level(code):
    return round(FADER[code],2)


def decode(data):
    """Decode FLOW 8 API 9 MixerState. Layout references in CONTROL-TRANSPORTS.md."""
    state = empty_state()
    state.update(src="ble", ts=time.time())
    p = 0
    for i, name in enumerate(INPUTS):
        if (p+27 > len(data) or data[p]!=i or data[p+23]!=i
                or data[p+26]>21 or p+27+data[p+26]>len(data)):
            raise ValueError("invalid input record")
        record = data[p:p+27+data[p+26]]
        flags = record[1]
        state["ch"][name] = dict(
            name=record[27:].decode("utf8","replace"), icon=int.from_bytes(record[24:26],"big"),
            mute=flags&1, solo=(flags>>6)&1, lowcut_on=(flags>>1)&1 if i<6 else 0,
            phase=(flags>>2)&1, phantom=(flags>>3)&1 if i<2 else 0,
            gain=record[2]/2-60, comp=round(record[3]/255,2),
            lowcut=int.from_bytes(record[4:6],"big") if i<6 else 0,
            pan=round((record[6]-127)/127,2), peq=eq(record[7:23],4), sends=[])
        p += len(record)
    if len(data)-p != 199:
        raise ValueError("unsupported mixer layout")
    for dest in (15,10,11,12,13):
        fx = dest in (12,13)
        size = 17 if fx else 52
        record = data[p:p+size]
        p += size
        if record[0]!=dest:
            raise ValueError("invalid bus record")
        flags = record[1]
        bus = dict(name="",icon=0,mute=flags&1,solo=0 if fx else (flags>>1)&1,
                   level_db=level(record[2]),pan=round((record[3]-127)/127,2))
        state["bus"][LABEL[dest]] = bus
        for i, name in enumerate(INPUTS):
            channel = state["ch"][name]
            value = level(record[(8 if fx else 5)+i])
            if dest==15:
                channel["level_db"] = value
            else:
                channel["sends"].append(value)
        if fx:
            bus["returns"] = [level(record[15]),level(record[16])]
            state["fx"][LABEL[dest]] = dict(
                p1=record[4],p2=record[5],p3=record[6],preset=record[7]+1,
                to_main=(flags>>1)&1,to_mon1=(flags>>2)&1,to_mon2=(flags>>3)&1)
        else:
            samples = int.from_bytes(record[48:52],"big")
            bus.update(limiter=record[4]/2-60,geq=eq(record[12:48],9),
                       delay_samples=samples,delay_ms=round(samples/48,3))
    state["phones_db"] = level(data[p])
    state["bus"]["PHONES"] = dict(name="",icon=0,level_db=state["phones_db"],mute=0,solo=0,pan=0.)
    flags = int.from_bytes(data[p+1:p+3],"little")
    bits = ("bt_usb","playback",None,None,"usb_mode","ch56_usb","ch78_usb",
            "mon_link","phones_src","phones_tap","main_pad","mon_pad","mon_tap")
    state["settings"] = {key:(flags>>k)&1 for k,key in enumerate(bits) if key}
    state["settings"].update(fx_bpm=int.from_bytes(data[p+3:p+5],"big"),mon_src=data[p+7])
    state["footswitch"] = (flags>>2)&1
    return state


class Parts:
    def __init__(self):
        self.seq = None
        self.parts = []

    def feed(self, v):
        if len(v)<6 or v[0]!=0x38 or not 2<=v[1]<=6 or sum(v[:-1])%256!=v[-1]:
            return
        seq, n = v[1:3], v[3]
        if n == 0:
            self.seq, self.parts = seq, []
        if self.seq != seq or n != len(self.parts) or n>=v[1]:
            return
        self.parts.append(bytes(v[4:-1]))
        if n+1==v[1]:
            self.seq = None
            return decode(b''.join(self.parts))
