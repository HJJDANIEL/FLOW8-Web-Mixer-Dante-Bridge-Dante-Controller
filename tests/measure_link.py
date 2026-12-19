"""Offline analog link check. Never opens an audio device or starts playback."""
import argparse
import json
import wave
from pathlib import Path

import numpy as np

RATE = 48000
WINDOW = 1024
SPAN = 960
HOP = 512
LIMIT = 240


def generate(path, seconds):
    rng = np.random.default_rng(817)
    with Path(path).open("xb") as stream, wave.open(stream, "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", ""))
        for _ in range(seconds):
            # Nonrepeating broadband test signal, peak below -30 dBFS.
            x = rng.integers(-1000, 1001, RATE, dtype=np.int16)
            f.writeframesraw(x.astype("<i2").tobytes())


def estimate(frame):
    x = frame[SPAN:SPAN + WINDOW, 0]
    x = x - x.mean()
    y = frame[:, 1]
    energy = x @ x
    # Normalize each candidate separately to tolerate analog gain changes.
    def sums(z):
        a = np.cumsum(np.r_[0., z])
        return a[WINDOW:] - a[:-WINDOW]
    variance = sums(y*y) - sums(y)**2 / WINDOW
    if energy < WINDOW * 4 or np.abs(frame).max() >= 32767:
        return None
    scores = np.abs(np.correlate(y, x, "valid")) / np.sqrt(energy * np.maximum(variance, 1.))
    scores[variance < WINDOW * 4] = 0
    peak = int(scores.argmax())
    if scores[peak] < .70 or peak in (0, 2*SPAN):
        return None
    if np.any((np.abs(np.arange(scores.size)-peak) > 4) & (scores > scores[peak] * .8)):
        return None
    return peak - SPAN


def measure(path, start, seconds, offset=0):
    count = int(seconds*RATE)
    if start < 0 or count < RATE or abs(offset) >= SPAN:
        raise ValueError("invalid interval or calibration")
    delays = []
    invalid = 0
    with wave.open(str(path), "rb") as f:
        if (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (2, 2, RATE):
            raise ValueError("expected 48 kHz stereo PCM16 WAV")
        pos = int(start*RATE)
        end = pos + count
        if end > f.getnframes():
            raise ValueError("requested interval exceeds recording")
        size = 2*SPAN + WINDOW
        while True:
            f.setpos(pos)
            frame = np.frombuffer(f.readframes(size), dtype="<i2").astype(float).reshape(-1, 2)
            if len(frame) != size:
                raise ValueError("truncated recording")
            lag = estimate(frame)
            if lag is None:
                invalid += 1
            else:
                delays.append(lag-offset)
            if pos + size == end:
                break
            pos = min(pos + HOP, end - size)
    times = np.asarray(delays)
    exceeded = int(np.sum(times >= LIMIT))
    # A one-frame guard covers integer peak rounding. Physical measurement
    # uncertainties beyond that still need to be evaluated by the operator.
    ok = bool(delays and not invalid and min(delays) >= 0 and max(delays)+1 < LIMIT)
    return dict(windows=len(delays)+invalid, invalid=invalid, at_least_5ms=exceeded,
                offset_frames=offset, window_check=ok,
                min_median_p99_max_ms=(np.percentile(times,[0,50,99,100])/48).round(4).tolist()
                if delays else None)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["generate","measure"])
    p.add_argument("wav")
    p.add_argument("--seconds", type=int, required=True)
    p.add_argument("--start", type=float, default=0)
    p.add_argument("--offset", type=int, default=0, help="measured recorder skew in frames")
    args = p.parse_args()
    if args.seconds < 1:
        p.error("positive duration required")
    if args.action == "generate":
        generate(args.wav, args.seconds)
    else:
        result = measure(args.wav, args.start, args.seconds, args.offset)
        print(json.dumps(result, indent=2))
        raise SystemExit(0 if result["window_check"] else 1)
