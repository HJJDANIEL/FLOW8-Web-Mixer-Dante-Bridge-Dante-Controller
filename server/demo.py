"""In-memory rehearsal session. Never start or fall back to this on Linux hardware."""
import math
import time

from .protocol import INPUTS, LABEL, OUTPUTS, SETTINGS, empty_state


def demo_state(scene=1):
    state = empty_state()
    state.update(src="demo", ts=time.time(), phones_db=-18,
                 snap_names=["Live", "Rehearsal", "Acoustic", "Speech"] + [""] * 11)
    names = ("Lead Vox", "B.Vox", "Guitar", "Bass", "Keys", "Playback", "USB / BT")
    levels = (-3.5, -7.1, -4.8, -6, -8.5, -11.5, -18.0)
    for k, key in enumerate(INPUTS):
        gains = [[0, -3, 2, 1], [0, -2, 3, 1], [2, -2, 2, 0], [3, -1, 0, 0],
                 [0, -2, 1, 1], [1, 0, 0, 2], [0, 0, 0, 0]][k]
        peq = [dict(hz=hz, db=g, q=q) for hz, g, q in
               zip([100, 500, 2000, 12000], gains, [0, 1.4, 1, 0])]
        state["ch"][key] = dict(
            name=names[k], icon=0, pan=(0, .16, -.23, 0, .12, 0, 0)[k],
            level_db=levels[k] - 2 * (scene - 1), mute=int((scene == 4 and k > 0) or k == 6),
            solo=0, phantom=0, phase=0, lowcut_on=int(k in (0, 1, 2)),
            lowcut=(95, 120, 80, 40, 60, 80, 0)[k], gain=[24, 21, 10, 14, 0, 0, 0][k],
            comp=[.32, .21, .15, .28, .1, .06, 0][k], peq=peq,
            sends=[-4-k*2, -15+k, -12-k*3, -18-k*2])
    for i, db in zip((9, 10, 11, 12, 13, 15), (-18, -4, -5, -10, -12, 0)):
        rec = dict(name=LABEL[i], icon=0, level_db=db, pan=0, mute=0, solo=0)
        if i in OUTPUTS:
            rec.update(delay_samples=0, delay_ms=0, limiter=-3,
                       geq=[dict(db=0, hz=hz, q=1.4) for hz in
                            (63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)])
        elif i in (12, 13):
            rec["returns"] = [-12, -18]
        state["bus"][LABEL[i]] = rec
    state["fx"] = {f"FX{k}": dict(preset=p, p1=x, p2=y, p3=0, to_main=1, to_mon1=0, to_mon2=0)
                   for k, p, x, y in ((1, 7, 42, 1), (2, 2, 26, 0))}
    state["settings"] = {key: 0 for key, _ in SETTINGS.values()}
    state["settings"].update(fx_bpm=120, fx_mute=0)
    return state


def demo_levels(state, t):
    """Synthetic levels for a 10-channel recording input: USB 1–8 then MAIN L/R."""
    levels = []
    stereo = [0., 0.]
    for i, k in enumerate((0, 1, 2, 3, 4, 4, 5, 5)):
        rec = state["ch"][INPUTS[k]]
        pulse = 6 * math.sin(t * (3.3 + i * .15) + i) + 3 * math.sin(t * 9 + i)
        db = min(0, -25 + .45 * rec["gain"] + pulse)
        levels.append(db)
        if not rec["mute"]:
            for side in (0, 1):
                balance = min(1, 1 + (2 * side - 1) * rec["pan"])
                stereo[side] += balance**2 * 10**((db + rec["level_db"]) / 10)
    # Recording exposes a pre-master L/R pair at USB 9/10. Streaming maps
    # the stereo mix to USB 1/2 and leaves the other lanes unused.
    lr = [max(-90, min(0, 10 * math.log10(p + 1e-12))) for p in stereo]
    return lr + [-90] * 8 if state["settings"]["usb_mode"] else levels + lr
