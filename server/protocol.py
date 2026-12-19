"""FLOW 8 command validation and wire codecs. See THIRD_PARTY.md for protocol sources."""
import bisect
import csv
import math
import re
import struct
import time
from dataclasses import dataclass
from pathlib import Path


DOCS = Path(__file__).resolve().parents[1] / "docs"
INPUTS = ("1", "2", "3", "4", "5/6", "7/8", "USB/BT")
MIXES = (10, 11, 12, 13, 15)
OUTPUTS = (10, 11, 15)
LABEL = {**dict(enumerate(INPUTS)), 9: "PHONES", 10: "MON1", 11: "MON2",
         12: "FX1", 13: "FX2", 15: "MAIN"}
MIDI_ID = (None, 0, 1, 2, 3, 4, 5, 6, 15, 10, 11, 12, 13)
# BLE ID -> (state field, SysEx byte offset)
SETTINGS = {
    1: ("bt_usb", 2568), 2: ("playback", 2569), 7: ("usb_mode", 2601),
    8: ("mon_src", 2593), 9: ("ch56_usb", 2603), 10: ("ch78_usb", 2604),
    11: ("mon_link", 2605), 12: ("phones_src", 2606), 13: ("phones_tap", 2607),
    14: ("main_pad", 2608), 15: ("mon_pad", 2609), 17: ("mon_tap", 2611),
}
FX_FIELDS = ("p1", "p2", "p3", "preset", "to_main", "to_mon1", "to_mon2")
DUMP_PREFIX = bytes.fromhex("f0 00 20 32 21")
DUMP_SIZE = 3068
DUMP_REQUEST = bytes.fromhex("4b 01 4c")


def _table(file, delimiter, size):
    with (DOCS / file).open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f, delimiter=delimiter)
        next(rows)
        table = {int(i): float(value.replace(",", ".")) for i, value, *_ in rows}
    return tuple(table[i] for i in range(size))


# The fader CSV uses ';' as separator and a decimal comma. There is no
# linear fallback: at 0 dB the right index is ~191, not ~223.
FADER = _table("flow8-fader-tabelle.csv", ";", 256)
LOW_CUT = _table("flow8-lowcut-mapping.csv", ",", 128)


def empty_state():
    return dict(src="none", ts=0, ch={}, bus={}, fx={}, settings={})


def path(i):
    return ("ch" if i < 7 else "bus", LABEL[i])


def unpack_sysex(frame):
    if (len(frame) != DUMP_SIZE or not frame.startswith(DUMP_PREFIX)
            or frame[-1] != 0xf7 or max(frame[5:-1]) > 127):
        raise ValueError("SysEx 帧格式错误")
    out = bytearray()
    for i in range(5, len(frame) - 4, 7):
        mask = frame[i]
        for k in range(6):
            out.append(frame[i + 1 + k] | (((mask >> k) & 1) << 7))
    return bytes(out)


def parse_dump(raw):
    if len(raw) != 2622 or not raw.startswith(b"FLOW"):
        raise ValueError("FLOW 状态长度或标识错误")

    def u16(p):
        return struct.unpack_from("<H", raw, p)[0]

    def f32(p, places=1):
        v = struct.unpack_from("<f", raw, p)[0]
        if not math.isfinite(v):
            raise ValueError(f"FLOW 状态包含无效数值 @{p}")
        return round(v, places)

    def level(src, dest):
        return f32(24 + 4 * (16 * src + dest))

    def eq(p, count, freq, q):
        return [dict(db=f32(p + 4*k), hz=u16(freq + 2*k), q=f32(q + 4*k, 2))
                for k in range(count)]

    state = empty_state()
    state.update(src="dump", ts=time.time(), phones_db=level(9, 9))
    for i, label in LABEL.items():
        n = 1164 + 26 * i
        name = re.match(rb"[ -~]*", raw[n:n + 21])[0].decode("ascii")
        # Inputs are sends to MAIN. Only outputs have diagonal masters.
        rec = dict(level_db=level(i, 15 if i < 7 else i), name=name, icon=u16(n - 2),
                   mute=raw[1048 + i], solo=raw[1064 + i], pan=f32(1096 + 4 * i, 2))
        if i < 7:
            g = 1580 + 56 * i
            rec.update(gain=f32(g), comp=f32(g + 4, 2), lowcut=u16(g + 8) if i < 6 else 0,
                       lowcut_on=raw[g - 4] if i < 6 else 0, phase=raw[g - 3],
                       phantom=raw[g - 2] if i < 2 else 0, sends=[level(i, d) for d in MIXES[:4]],
                       peq=eq(g + 12, 4, g + 28, g + 36))
        elif i in (12, 13):
            rec["returns"] = [level(i, 10), level(i, 11)]
        elif i in OUTPUTS:
            b = 1972 + 100 * (i - 10)
            samples = u16(b + 92)
            rec.update(limiter=f32(b - 4), delay_samples=samples,
                       delay_ms=round(samples / 48, 3), geq=eq(b, 9, b + 36, b + 56))
        state[path(i)[0]][label] = rec
    for k in range(2):
        o = 2578 + 7*k
        state["fx"][LABEL[12+k]] = dict(zip(FX_FIELDS, raw[o:o+7]))
    state["settings"] = {key: raw[o] for key, o in SETTINGS.values()}
    state["settings"]["fx_bpm"] = u16(2576)
    return state


def snapshot_names(packet):
    if len(packet) < 4 or packet[0] != 0x27:
        return None
    names = []
    i = 2
    while i < len(packet) - 1 and len(names) < 15:
        size = packet[i]
        i += 1
        if i + size > len(packet) - 1:
            return None
        names.append(packet[i:i+size].decode("utf-8", "replace"))
        i += size
    return names


def q_code(q):
    if q <= 0:
        return 0
    if q < 10.7:
        return max(1, min(101, math.floor((q - .3) * 10 + .5) + 1))
    return math.floor(q - 11 + .5) + 102


def number(d, key, low, high, integer=False):
    val = d.get(key)
    if (type(val) not in (int, float) or (integer and type(val) is not int)
            or not low <= val <= high):
        raise ValueError(f"{key} 需要{'整数' if integer else '数值'} {low}…{high}")
    return val


def uint(d, key, high=1, low=0):
    return number(d, key, low, high, integer=True)


def expect_id(d, valid):
    i = uint(d, "id", 15)
    if i not in valid:
        raise ValueError("当前通道不支持此操作")
    return i


def phantom_guard(i, d):
    if i not in (0, 1) or d.get("confirm") is not True:
        raise ValueError("+48V 仅限 MIC 1/2，需单独确认")


@dataclass
class Write:
    transport: str
    data: bytes
    changes: dict  # tuple path -> new value (after a successful write)

    def apply(self, state, demo=False):
        for keys, value in self.changes.items():
            dest = state
            for k in keys[:-1]:
                if isinstance(k, int):
                    dest = dest[k]
                else:
                    if k not in dest:
                        if k == "sends":
                            dest[k] = [None] * 4
                        elif k in ("peq", "geq"):
                            dest[k] = [{} for _ in range(4 if k == "peq" else 9)]
                        else:
                            dest[k] = {}
                    dest = dest[k]
            dest[keys[-1]] = value
            if (demo and keys[:1] == ("bus",) and keys[1] in ("MON1", "MON2")
                    and keys[2] == "geq" and state["settings"]["mon_link"]):
                other = "MON2" if keys[1] == "MON1" else "MON1"
                state["bus"][other]["geq"][keys[3]][keys[4]] = value
        if self.changes:
            state.update(src="demo" if demo else "shadow", ts=time.time())


def _midi(d):
    if d["cmd"] == "tap":
        return Write("midi", bytes.fromhex("9f 00 64"), {})
    ch = uint(d, "ch", 16, 1)
    v = uint(d, "v", 127)
    if d["cmd"] == "pc":
        if ch in (14, 15) and 1 <= v <= 16:
            changes = {("fx", LABEL[ch-2], "preset"): v}
        elif ch == 16 and 1 <= v <= 15:
            changes = {("last_snapshot",): v}
        else:
            raise ValueError("仅支持 FX 预设 1…16 和快照 1…15，禁止复位")
        return Write("midi", bytes((0xc0 + ch - 1, v)), changes)

    cc = uint(d, "cc", 127)
    changes = {}
    if ch in (14, 15) and cc in (1, 2, 3):
        if cc != 2 and v > 100:
            raise ValueError("FX 参数范围为 0…100")
        changes[("fx", LABEL[ch-2], f"p{cc}")] = int(v != 0) if cc == 2 else v
    elif ch == 16 and cc == 1:
        changes[("settings", "fx_mute")] = int(v >= 64)
    elif ch <= 12:
        i = MIDI_ID[ch]
        root = path(i)
        # Observed on firmware 11749 (CC 26=-53.622047, 111=-0.078740).
        # Code 0 is off. Exact unity uses BLE 0x06 index 191.
        level = -144 if v == 0 else round(v * 80 / 127 - 70, 1)
        if cc == 7:
            changes[root + ("level_db",)] = level
        elif cc == 10:
            changes[root + ("pan",)] = round(max(-1, (v-64) / 63), 2)
        elif ch <= 7 and cc in (5, 6, 12):
            if cc == 12:
                phantom_guard(i, d)
            changes[root + ({5: "mute", 6: "solo", 12: "phantom"}[cc],)] = int(v >= 64)
        elif cc == 8 and ch <= 10:
            if ch <= 7:
                changes[root + ("gain",)] = round(v / 127 * 80 - 20, 1)
            else:
                changes[root + ("limiter",)] = round(v / 127 * 30 - 30, 1)
        elif cc == 9 and ch < 7:
            changes[root + ("lowcut",)] = int(LOW_CUT[v])
        elif cc == 11 and ch <= 7:
            changes[root + ("comp",)] = uint(d, "v", 100) / 100
        elif ch <= 7 and 14 <= cc <= 17:
            changes[root + ("sends", cc-14)] = level
        elif ch <= 10:
            eq, count, base = ("peq", 4, 1) if ch <= 7 else ("geq", 9, 11)
            if base <= cc < base + count:
                changes[root + (eq, cc-base, "db")] = round(max(-15, (v-64)*15/63), 1)
            elif 21 <= cc < 21 + count:
                changes[root + (eq, cc-21, "hz")] = int(20 * 1000**(v / 127))
            elif 31 <= cc < 31 + count:
                changes[root + (eq, cc-31, "q")] = round(v * 19.7 / 127, 2)
    if not changes:
        raise ValueError(f"不支持 MIDI CH{ch} CC{cc}")
    return Write("midi", bytes((0xb0 + ch - 1, cc, v)), changes)


def _ble(d, state):
    op = d.get("op")
    changes = {}
    if op in ("mute", "phase", "solo", "phantom"):
        i = expect_id(d, range(7) if op in ("phase", "phantom") else LABEL)
        if op == "phantom":
            phantom_guard(i, d)
        opcode = {"mute": 8, "phase": 16, "solo": 1, "phantom": 21}[op]
        v = uint(d, "v")
        body = bytes((i, v))
        changes[path(i) + (op,)] = v
    elif op == "lowcut":
        i = expect_id(d, range(6))
        v, hz = uint(d, "v"), uint(d, "hz", 600, 20)
        opcode, body = 4, struct.pack(">BBH", i, v, hz)
        changes[path(i) + ("lowcut_on",)] = v
        changes[path(i) + ("lowcut",)] = hz
    elif op == "snapshot":
        slot = uint(d, "slot", 15, 1)
        edit = d.get("edit")
        names = state.get("snap_names")
        if (edit not in ("save","rename","delete") or d.get("confirm") is not True
                or not names or len(names) < slot or d.get("expected") != names[slot-1]):
            raise ValueError("机内快照操作需确认槽位与当前名称")
        opcode = {"save": 0x19, "rename": 0x32, "delete": 0x12}[edit]
        body = bytes((slot-1,))
        if edit != "delete":
            text = d.get("text")
            if not isinstance(text, str) or not re.fullmatch("[ -~]{1,20}", text):
                raise ValueError("机内快照名仅限 1–20 个 ASCII 字符")
            body += bytes((len(text),)) + text.encode("ascii")
    elif op == "footswitch":
        opcode, body = 0x25, bytes([3, 1, uint(d, "v")])
        if d.get("confirm") is not True:
            raise ValueError("脚踏模式需要确认")
        changes[("footswitch",)] = d["v"]
    elif op in ("setting", "usbmode"):
        sid = 7 if op == "usbmode" else uint(d, "sid", 17)
        if sid not in SETTINGS:
            raise ValueError("未支持此设备设置")
        v = uint(d, "v", 2 if sid == 8 else 1)
        opcode, body = 0x25, bytes((sid, 1, v))
        changes[("settings", SETTINGS[sid][0])] = v
    elif op in ("gain", "limiter"):
        i = expect_id(d, range(6) if op == "gain" else OUTPUTS)
        db = number(d, "db", -20, 60) if op == "gain" else number(d, "db", -30, 0)
        code = math.floor((db + 60) * 2 + .5)
        opcode, body = (2 if op == "gain" else 0x14), bytes((i, code))
        changes[path(i) + (op,)] = code / 2 - 60
    elif op == "comp":
        i = expect_id(d, range(7))
        x = number(d, "x", 0, 1)
        opcode, body = 0x13, bytes((i, int(x * 255)))
        changes[path(i) + ("comp",)] = x
    elif op == "pan":
        i = expect_id(d, LABEL)
        p = number(d, "p", -1, 1)
        opcode, body = 0, bytes((i, int(p * 127 + 127)))
        changes[path(i) + ("pan",)] = p
    elif op in ("peq", "geq"):
        i = expect_id(d, range(7) if op == "peq" else OUTPUTS)
        k = uint(d, "band", 3 if op == "peq" else 8)
        hz, q, db = uint(d, "hz", 20000, 20), number(d, "q", 0, 20), number(d, "db", -15, 15)
        opcode = 9 if op == "peq" else 3
        body = struct.pack(">BBHBB", i, k, hz, q_code(q), math.floor(db / 15 * 127 + 127.5))
        for field, val in (("hz", hz), ("q", q), ("db", db)):
            changes[path(i) + (op, k, field)] = val
    elif op in ("phones", "send"):
        i = 9 if op == "phones" else expect_id(d, (*MIXES, 9))
        src = 9 if op == "phones" else uint(d, "src", 15)
        fx_return = src in (12, 13) and i in (10, 11)
        if src != i and not fx_return and (src > 6 or i not in MIXES):
            raise ValueError("无效发送路径")
        idx = bisect.bisect_right(FADER, number(d, "db", -144, 10)) - 1
        opcode, body = 6, bytes((src, i, idx))
        val = round(FADER[idx], 2)
        if i == 9:
            changes[("phones_db",)] = val
        key = ("level_db",) if src == i or i == 15 else ("sends", i - 10)
        if fx_return:
            key = ("returns", i - 10)
        changes[path(src) + key] = val
    elif op == "rename":
        i = expect_id(d, LABEL)
        text = d.get("text")
        if not isinstance(text, str) or not re.fullmatch("[ -~]{0,21}", text):
            raise ValueError("通道名仅支持 21 个以内 ASCII 可打印字符")
        bucket, channel = path(i)
        icon = uint(d, "icon", 65535) if "icon" in d else state[bucket].get(channel, {}).get("icon", 0)
        opcode, body = 5, struct.pack(">BHB", i, icon, len(text)) + text.encode("ascii")
        changes[path(i) + ("name",)] = text
        changes[path(i) + ("icon",)] = icon
    elif op == "delay":
        i = expect_id(d, OUTPUTS)
        n = uint(d, "samples", 16368)
        opcode, body = 0x4a, struct.pack(">BI", i, n)
        changes[path(i) + ("delay_samples",)] = n
        changes[path(i) + ("delay_ms",)] = round(n / 48, 3)
    elif op == "fx":
        i = expect_id(d, (12, 13))
        bits = uint(d, "bits", 7)
        params = [uint(d, "p1", 100), uint(d, "p2"), uint(d, "p3", 100)]
        opcode, body = 0x11, bytes([i, *params, bits])
        for key, val in zip(("p1", "p2", "p3"), params):
            changes[("fx", LABEL[i], key)] = val
        for j, key in enumerate(FX_FIELDS[4:]):
            changes[("fx", LABEL[i], key)] = bits >> j & 1
    elif op == "fxpreset":
        i, v = expect_id(d, (12, 13)), uint(d, "v", 16, 1)
        opcode, body = 0x31, bytes((i, v - 1))
        changes[("fx", LABEL[i], "preset")] = v
    elif op == "fxtempo":
        bpm = uint(d, "bpm", 300, 20)
        opcode, body = 0x40, struct.pack(">H", bpm)
        changes[("settings", "fx_bpm")] = bpm
    elif op == "output":
        opcode, body = 0x41, bytes([expect_id(d, MIXES)])
    else:
        raise ValueError("未知 BLE 指令")
    packet = bytes((opcode, 1)) + body
    return Write("ble", packet + bytes((sum(packet) & 255,)), changes)


def encode(d, state):
    if d.get("cmd") in ("cc", "pc", "tap"):
        return _midi(d)
    if d.get("cmd") == "ble":
        return _ble(d, state)
    if d.get("cmd") == "dump":
        return Write("ble", DUMP_REQUEST, {})
    raise ValueError("未知命令")


def linked_writes(request, write, state):
    """Expand only addressed monitor controls, at execution time after queued link changes."""
    if not state["settings"].get("mon_link"):
        return (write,)
    d = request
    if d["cmd"] == "cc":
        ch, cc = d["ch"], d["cc"]
        if ch in (9,10):
            other = dict(d,ch=19-ch)
        elif ch<=7 and cc in (14,15):
            other = dict(d,cc=29-cc)
        else:
            return (write,)
    elif d["cmd"] == "ble" and d.get("id") in (10,11) and d.get("op") in (
            "send","mute","solo","delay","geq","pan","rename"):
        other = dict(d,id=21-d["id"])
        if d["op"]=="send" and d["src"]==d["id"]:
            other["src"] = other["id"]
    else:
        return (write,)
    return write,encode(other,state)
