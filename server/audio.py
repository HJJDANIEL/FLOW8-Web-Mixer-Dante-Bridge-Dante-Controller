"""Read from ALSA or consume bridge telemetry, never both at the same time."""
import asyncio
import json
import math
import os
import sys
import time
from array import array
from contextlib import asynccontextmanager
from pathlib import Path

from .demo import demo_levels

CHANNELS = 10
RATE = 48000
HZ = 20
FULL = 2**31
CLIP = 0x7FFFFF00
CHUNK = RATE // HZ * CHANNELS * 4


def silence():
    return [dict(db=-90, hold=-90, peak=0, clip=0) for _ in range(CHANNELS)]


def set_peak(meter, peak):
    db = round(max(-90, 20 * math.log10(max(1, peak) / FULL)), 1)
    meter.update(db=db, peak=peak, hold=max(db, meter["hold"] - 1.5),
                 clip=meter["clip"] + int(peak >= CLIP))


def measure(raw, meters):
    samples = array("i")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()
    for i, meter in enumerate(meters):
        channel = samples[i::CHANNELS]
        set_peak(meter, max(max(channel), -min(channel)))


@asynccontextmanager
async def subprocess(*argv, capture=True):
    """Keep ownership of child processes and reap on errors, shutdown or timeout."""
    proc = await asyncio.create_subprocess_exec(
        *argv, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE if capture else asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE, env=CHILD_ENV)
    try:
        yield proc
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.communicate()
        await proc.wait()


CHILD_ENV = {k: v for k, v in os.environ.items() if k != "FLOW8_PASSWORD"}
CHILD_ENV["LC_ALL"] = "C"


async def alsa_capture(mixer, args):
    status = mixer.status
    while True:
        try:
            async with subprocess(
                "arecord", "-D", args.card, "-f", "S32_LE", "-r", str(RATE),
                "-c", str(CHANNELS), f"--period-size={args.period}",
                f"--buffer-size={args.buffer}", "-t", "raw", "-q"
            ) as proc:
                async def drain():
                    async for line in proc.stderr:
                        if b"overrun" in line or b"underrun" in line:
                            status["xruns"] += 1
                        else:
                            status["capture_error"] = line.decode(errors="replace").strip()[:160]
                task = asyncio.create_task(drain())
                try:
                    while True:
                        raw = await asyncio.wait_for(proc.stdout.readexactly(CHUNK), 3)
                        measure(raw, mixer.meters)
                        status.update(capture="run", ts=time.time(), capture_error="")
                finally:
                    if proc.stdout.at_eof():
                        await asyncio.wait({task}, timeout=.1)
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        except (OSError, asyncio.IncompleteReadError, asyncio.TimeoutError) as exc:
            status.update(capture="error", capture_error=status.get("capture_error")
                          or str(exc)[:160] or "ALSA 采集超时")
            mixer.meters = silence()
            await asyncio.sleep(1)


def read_bridge(path, now):
    if path.stat().st_size > 65536:
        raise ValueError("桥接状态文件过大")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("capture") not in ("run", "stop", "error"):
        raise ValueError("未识别的桥接状态")
    if not -1 <= now - data["ts"] <= 2:
        raise ValueError("桥接状态超时")
    bridge = data["aes67"]
    if (not isinstance(bridge, dict) or bridge.get("state") not in
              ("waiting", "testing", "sending", "running", "error", "stopped", "offline")):
        raise ValueError("未识别的 AES67 状态")
    meters = data.get("meters") if data["capture"] == "run" else silence()
    if not isinstance(meters, list) or len(meters) != CHANNELS or not all(
            isinstance(m, dict) and all(math.isfinite(m[k]) for k in ("db", "hold", "peak", "clip"))
            for m in meters):
        raise ValueError("桥接电平数据异常")
    update = dict(capture=data["capture"], ts=data["ts"], xruns=data.get("xruns"),
                  aes67=bridge, capture_error="")
    json.dumps(update, allow_nan=False)
    return meters, update


async def capture(mixer, args):
    if not args.demo and not args.bridge_status:
        return await alsa_capture(mixer, args)
    while True:
        if args.demo:
            for meter, db in zip(mixer.meters, demo_levels(mixer.state, time.monotonic())):
                set_peak(meter, round(FULL * 10**(db / 20)))
            mixer.status.update(capture="run", ts=time.time())
        else:
            try:
                mixer.meters, update = read_bridge(Path(args.bridge_status), time.time())
                mixer.status.update(update)
            except (OSError, KeyError, TypeError, ValueError, OverflowError, RecursionError) as exc:
                message = str(exc)[:160]
                mixer.meters = silence()
                mixer.status.update(capture="stop", xruns=None, capture_error=message,
                                    aes67=dict(state="offline", message=message, streams=[]))
        await asyncio.sleep(1 / HZ)
