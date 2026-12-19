"""Plan a scoped recall from server storage. Never execute saved commands."""
import asyncio
import math
import time

from .desk import MASK
from .protocol import FADER, SETTINGS, MIDI_ID, LABEL, encode, linked_writes, path, number, uint


def select(desk, request):
    if desk.error or request.get("confirm") is not True or request.get("rev") != desk.data["rev"]:
        raise ValueError("请核对快照版本并重新确认")
    mask = request.get("mask")
    if not isinstance(mask, dict) or set(mask) != MASK or any(type(x) is not bool for x in mask.values()):
        raise ValueError("调用范围无效")
    groups = {key for key in MASK if mask[key]}
    if request.get("previous") is True:
        target = desk.recovery
    else:
        library = desk.data["library"]
        item = library[uint(request, "index", len(library)-1)]
        groups &= {key for key in MASK if item["mask"].get(key)}
        target = item["data"]
    if not groups or not target:
        raise ValueError("快照或调用范围为空")
    return target, groups


def value(state, key):
    try:
        for part in key:
            state = state[part]
        return state
    except (KeyError, IndexError, TypeError):
        return None


def matches(actual, target, wire, key, midi):
    if actual == target or actual == wire:
        return True
    if not midi or not isinstance(actual, (float, int)):
        return False
    # BLE readback quantizes the MIDI target to the mixer's own scale.
    field = key[-1]
    if field == "level_db" or "sends" in key:
        tol = 0 if wire < -70 else 1.9 if wire < -59 else .65 if wire < -20 else .34
    else:
        tol = {"gain":.51, "limiter":.51, "q":.55 if wire >= 10 else .16,
               "hz":1, "db":.11, "pan":.011}.get(field, 0)
    return abs(actual-wire) <= tol


def plan(state, saved, groups):
    batches, checks = [], {}
    settings = saved.get("settings", {})
    link = state["settings"].get("mon_link")
    if "ROUT" in groups and settings.get("mon_link") is not None:
        link = uint(settings, "mon_link")
    linked = dict(state, settings=dict(state["settings"], mon_link=link))
    changed_link = link != state["settings"].get("mon_link")

    def add(req, target=None, force=False):
        write = encode(req, state)
        parts = linked_writes(req, write, linked)
        needs = force
        for part in parts:
            for key, wire in part.changes.items():
                desired = wire if target is None else target
                check = (desired, wire, req["cmd"] == "cc")
                checks[key] = check
                actual = value(state, key)
                if not matches(actual, desired, wire, key, check[2]):
                    needs = True
        if needs:
            # Keep PC and BLE barriers. Never merge across link or preset changes.
            if (req["cmd"] == "cc" and batches and batches[-1][0].transport == "midi"
                    and batches[-1][0].data[0] & 0xf0 == 0xb0
                    and len(batches[-1])+len(parts) <= 32):
                batches[-1].extend(parts)
            else:
                batches.append(list(parts))

    def ble(op, i, force=False, **args):
        if op in ("send", "phones"):
            db = number(args,"db",-144,10)
            # BLE values are read rounded to two decimals. Recover that exact step.
            args["db"] = next((v for v in FADER if round(v,2)==db),db)
            add(dict(cmd="ble", op=op, id=i, **args), db, force)
            return
        add(dict(cmd="ble", op=op, id=i, **args), force=force)

    if "ROUT" in groups and settings.get("mon_link") is not None:
        ble("setting", 0, sid=11, v=link)
    for i in (*range(7), 15, 10, 11, 12, 13):
        group = "CH" if i<7 else "MAIN" if i==15 else "MON" if i<12 else "FX"
        if group not in groups or (link and i == 11):
            continue
        r = value(saved, path(i)) or {}
        ch = MIDI_ID.index(i)
        force_mon = changed_link and group == "MON"

        def cc(code, x, raw, force=False):
            v = max(0, min(127, math.floor(raw+.5)))
            add(dict(cmd="cc", ch=ch, cc=code, v=v), x, force or force_mon)

        def fader(dest, x, code, force=False):
            if x is None:
                return
            number({"db":x}, "db", -144, 10)
            if x == 0 or x < -70 or code is None:
                ble("send", dest, force or force_mon, src=i, db=x)
            else:
                cc(code, x, max(1,127*(x+70)/80), force)

        if group == "FX":
            f = saved["fx"][LABEL[i]]
            preset_changed = f["preset"] != state["fx"][LABEL[i]]["preset"]
            add(dict(cmd="pc", ch=i+2, v=f["preset"]))
            if f.get("p1") is not None:
                mask = sum(uint(f,k)<<n for n,k in enumerate(("to_main","to_mon1","to_mon2")))
                if link:
                    mask = (mask & 1) | (6 if mask & 2 else 0)
                ble("fx", i, preset_changed or changed_link, bits=mask, p1=f["p1"], p2=f["p2"], p3=f["p3"])
            for n,x in enumerate(r.get("returns",[])[:2]):
                fader(10+n, r["returns"][0] if link else x, None, changed_link)
        if r.get("name") is not None:
            ble("rename", i, force_mon, text=r["name"])
        if i<6:
            if r.get("gain") is not None:
                x = number(r,"gain",-20,60)
                if x == 0:
                    ble("gain", i, db=0)
                else:
                    cc(8,x,127*(x+20)/80)
            if r.get("lowcut") is not None and r.get("lowcut_on") is not None:
                ble("lowcut", i, hz=r["lowcut"], v=r["lowcut_on"])
        if i<7:
            if r.get("phase") is not None:
                ble("phase", i, v=r["phase"])
            if r.get("comp") is not None:
                x = number(r,"comp",0,1)
                cc(11,x,100*x)
            for n,x in enumerate(r.get("sends",[])[:4]):
                if not (link and n==1):
                    fader(10+n,x,14+n,changed_link and n<2)
        if i in (10,11,15):
            if r.get("delay_ms") is not None:
                ble("delay", i, force_mon, samples=round(r["delay_ms"]*48))
            if r.get("limiter") is not None:
                x = number(r,"limiter",-30,0)
                cc(8,x,127*(x+30)/30)
        bands = [] if group == "FX" else r.get("peq" if i<7 else "geq", [])
        for n,b in enumerate(bands):
            if n >= (4 if i<7 else 9):
                raise ValueError("EQ 频段超出范围")
            if b.get("db") is not None:
                x = number(b,"db",-15,15)
                cc((1 if i<7 else 11)+n,x,64+x*63/15)
            if b.get("hz") is not None:
                x = number(b,"hz",20,20000)
                cc(21+n,x,127*math.log(x/20,1000))
            if b.get("q") is not None:
                x = number(b,"q",0,20)
                cc(31+n,x,x*127/19.7)
        if r.get("pan") is not None:
            x = number(r,"pan",-1,1)
            cc(10,x,64+63*x)
        fader(15 if i<7 else i,r.get("level_db"),7)
        if r.get("mute") is not None:
            x = uint(r,"mute")
            if i<7:
                cc(5,x,127*x)
            else:
                ble("mute", i, force_mon, v=x)
    if "FX" in groups and settings.get("fx_bpm") is not None:
        changed = saved["fx"]["FX2"]["preset"] != state["fx"]["FX2"]["preset"]
        ble("fxtempo",13,changed,bpm=settings["fx_bpm"])
    if "ROUT" in groups:
        for sid,(key,_) in SETTINGS.items():
            if sid not in (7,11) and settings.get(key) is not None:
                ble("setting",0,sid=sid,v=settings[key])
        if saved.get("phones_db") is not None:
            ble("phones",9,db=saved["phones_db"])
    return batches, checks


def mismatches(state, checks):
    return [".".join(map(str,k)) for k,(target,wire,midi) in checks.items()
            if not matches(value(state,k),target,wire,k,midi)]


async def recall(mixer, request):
    saved, groups = select(mixer.desk, request)
    dev = mixer.devices
    if mixer.restoring or (dev and dev.available.is_set()):
        raise ValueError("设备正在写入，请稍后重试")
    mixer.restoring = True
    sent = packets = 0
    started = time.monotonic()
    try:
        if dev:
            client = dev.ble
            if client is None or mixer.status["midi"] != "run":
                raise ValueError("请先连接蓝牙和 MIDI")
            await dev.fresh_mix(client)
        # A different browser may have changed the library during readback.
        select(mixer.desk, request)
        try:
            batches, checks = plan(mixer.state, saved, groups)
        except (TypeError, KeyError, IndexError, OverflowError, AttributeError) as exc:
            raise ValueError("快照格式无效，未写入") from exc
        if not checks:
            raise ValueError("所选范围没有可恢复的参数")
        for batch in batches:
            if dev:
                if time.monotonic()-started > 20:
                    raise TimeoutError("剩余指令已停止，请检查当前状态")
                await dev.send_group(client, batch)
            else:
                for part in batch:
                    mixer.simulate(part)
            sent += len(batch)
            packets += 1
        for attempt in range(2):
            if dev and sent:
                await dev.fresh_mix(client)
            missing = mismatches(mixer.state, checks)
            if not missing or not dev or not sent:
                break
        if missing:
            raise ValueError(f"已发送 {sent} 条，回读有 {len(missing)} 项不符 · " + "、".join(missing[:4]))
        return dict(sent=sent, batches=packets, checked=len(checks),
                    elapsed_ms=round((time.monotonic()-started)*1000))
    except (OSError, RuntimeError, asyncio.TimeoutError) as exc:
        raise ValueError(f"已提交 {sent} 条，未完成校验 · {str(exc)[:80] or '设备超时'}") from exc
    finally:
        mixer.restoring = False
