"""Line up a separate microphone recording with a camera clip by their sound.

Clocks are not used: a camera's clock is often minutes off. The loudness curve
of both recordings finds the rough position, then the waveform itself is
compared at several points, which also shows how far the two devices' clocks
drift apart over the take. Standard library and ffmpeg only.
"""
from __future__ import annotations

import array
import json
import math
import os
import shutil
import subprocess
from itertools import accumulate
from operator import mul
from pathlib import Path

RATE = 8000
MIN_OVERLAP = 3.0       # seconds both recordings must share
MIN_SCORE = 0.35        # loudness curves this alike ...
MIN_LEAD = 0.12         # ... and this much better than any other position


def tool(name: str) -> str:
    found = shutil.which(name)
    for d in ("/opt/homebrew/bin", "/usr/local/bin"):
        if not found and os.access(f"{d}/{name}", os.X_OK):
            found = f"{d}/{name}"
    if not found:
        raise RuntimeError(f"{name} is not installed")
    return found


def probe(path: Path) -> dict:
    """Duration in seconds and the kinds of streams; raises ValueError for an unreadable file."""
    r = subprocess.run([tool("ffprobe"), "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                        "-of", "json", str(path)], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
        return {"duration": float(d["format"]["duration"]), "kinds": [s.get("codec_type") for s in d["streams"]]}
    except (ValueError, KeyError) as e:
        raise ValueError(f"{Path(path).name} cannot be read: {r.stderr.strip()[-200:]}") from e


def samples(path: Path) -> array.array:
    r = subprocess.run([tool("ffmpeg"), "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-vn",
                        "-af", "highpass=f=150,lowpass=f=3000", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
                       capture_output=True)
    if r.returncode or not r.stdout:
        raise ValueError(f"no sound could be read from {Path(path).name}: {r.stderr.decode(errors='replace')[-200:]}")
    out = array.array("h")
    out.frombytes(r.stdout[:len(r.stdout) // 2 * 2])
    return out


def envelope(x: array.array, hop: int) -> list[float]:
    out = []
    for i in range(0, len(x) - hop + 1, hop):
        part = x[i:i + hop]
        out.append(math.log10(1.0 + math.sqrt(sum(map(mul, part, part)) / hop)))
    # Dead silence (a muted or gated mic) would otherwise outweigh all the speech.
    heard = sorted(v for v in out if v > 0)
    floor = heard[len(heard) // 2] - 0.7 if heard else 0.0
    return [max(v, floor) for v in out]


def _curve(a: list[float], b: list[float], least: int) -> list[tuple[float, int]]:
    """(likeness, lag) for every lag; b[i] sits at a[i + lag]."""
    def sums(v: list[float]) -> tuple[list[float], list[float]]:
        return [0.0, *accumulate(v)], [0.0, *accumulate(map(mul, v, v))]
    (a1, a2), (b1, b2) = sums(a), sums(b)
    out = []
    for lag in range(least - len(b), len(a) - least + 1):
        s, e = max(0, lag), min(len(a), len(b) + lag)
        n = e - s
        sa, sb = a1[e] - a1[s], b1[e - lag] - b1[s - lag]
        va = a2[e] - a2[s] - sa * sa / n
        vb = b2[e - lag] - b2[s - lag] - sb * sb / n
        if va <= 1e-9 or vb <= 1e-9:
            continue
        r = (sum(map(mul, a[s:e], b[s - lag:e - lag])) - sa * sb / n) / math.sqrt(va * vb)
        # A short overlap is alike by luck more easily.
        out.append((r * math.sqrt(n / (n + 10 * least / MIN_OVERLAP)), lag))
    return out


def _fine(a: array.array, b: array.array, at: int, rough: int, reach: int, width: int) -> tuple[float, int]:
    """Best exact lag for the piece of b starting at ``at``; a[i + lag] is b[i]."""
    piece = b[at:at + width]
    pb = math.sqrt(sum(map(mul, piece, piece))) or 1.0
    best = (0.0, rough)
    lo = max(0, at + rough - reach)
    hi = min(len(a) - width, at + rough + reach)
    if hi < lo:
        return best
    sq = [0, *accumulate(map(mul, a[lo:hi + width], a[lo:hi + width]))]
    for p in range(lo, hi + 1):
        pa = math.sqrt(sq[p - lo + width] - sq[p - lo]) or 1.0
        # A microphone may be wired the other way round, so the sign does not matter.
        r = abs(sum(map(mul, piece, a[p:p + width]))) / (pa * pb)
        if r > best[0]:
            best = (r, p - at)
    return best


def match(clip: Path, mic: Path) -> dict:
    """Where the clip sits in the mic recording.

    ``offset``: the mic time, in seconds, of the clip's first frame (negative
    when the camera started first). ``rate``: mic seconds per camera second.
    """
    a, b = samples(mic), samples(clip)
    hop = RATE // 20 if max(len(a), len(b)) < 900 * RATE else RATE // 10
    least = int(MIN_OVERLAP * RATE / hop)
    if min(len(a), len(b)) < least * hop:
        return {"ok": False, "score": 0.0, "lead": 0.0, "why": "the recording is too short"}
    ranked = sorted(_curve(envelope(a, hop), envelope(b, hop), least), reverse=True)
    if not ranked:
        return {"ok": False, "score": 0.0, "lead": 0.0, "why": "one of the recordings is silent"}
    score, lag = ranked[0]
    rival = next((r for r, l in ranked if abs(l - lag) * hop > RATE), 0.0)
    out = {"ok": score >= MIN_SCORE and score - rival >= MIN_LEAD, "score": round(score, 3), "lead": round(score - rival, 3)}
    if not out["ok"]:
        return {**out, "why": "the sound does not match"}

    rough, width = lag * hop, 2 * RATE
    start, end = max(0, -rough), min(len(b), len(a) - rough)
    points = []
    spots = 9
    for k in range(spots):
        lo = start + (end - start) * k // spots
        hi = max(lo, min(start + (end - start) * (k + 1) // spots, end) - width)
        # The loudest of a few pieces: silence says nothing about position.
        picks = range(lo, hi + 1, max(1, (hi - lo) // 8))
        at = max(picks, key=lambda p: sum(map(abs, b[p:p + width:7])))
        r, exact = _fine(a, b, at, rough, hop * 3, width)
        if r >= 0.15:
            points.append((at / RATE, exact / RATE))
    if points:
        offset, rate, spread, agree = _line(points)
    if not points or agree < 3:
        # Loudness alone can be alike by luck, so the waveform has to confirm it.
        return {**out, "ok": False, "why": "the sound does not match"}
    return {**out, "offset": round(offset, 5), "rate": round(rate, 8), "points": agree, "spread_ms": round(spread * 1000, 1)}


def _line(points: list[tuple[float, float]]) -> tuple[float, float, float, int]:
    """Offset, drift, largest error and number of points, through those most of them agree on."""
    best: tuple[int, float, list[tuple[float, float]]] = (0, 0.0, [])
    for i, (t0, d0) in enumerate(points):
        for t1, d1 in points[i + 1:] + [(t0 + 1.0, d0)]:
            slope = (d1 - d0) / (t1 - t0) if t1 != t0 else 0.0
            if abs(slope) > 3e-4:       # no real device is further off than this
                continue
            near = [(t, d) for t, d in points if abs(d - d0 - slope * (t - t0)) < 0.006]
            off = sum(abs(d - d0 - slope * (t - t0)) for t, d in near)
            if (len(near), -off) > (best[0], -best[1]) or not best[2]:
                best = (len(near), off, near)
    near = best[2]
    n = len(near)
    mt, md = sum(t for t, _ in near) / n, sum(d for _, d in near) / n
    var = sum((t - mt) ** 2 for t, _ in near)
    long_enough = n >= 3 and max(t for t, _ in near) - min(t for t, _ in near) > 30
    slope = sum((t - mt) * (d - md) for t, d in near) / var if long_enough and var else 0.0
    spread = max(abs(d - md - slope * (t - mt)) for t, d in near)
    return md - slope * mt, 1.0 + slope, spread, n


def combine(clip: Path, mic: Path, m: dict, out: Path) -> None:
    """One video: the camera's picture untouched, the mic as first sound track, the camera's sound as second."""
    length = probe(clip)["duration"]
    # Stretch the mic onto the camera's clock. At 192 kHz a whole-number rate is precise to 3 parts per million.
    speed = round(192000 * m["rate"])
    chain = [f"aresample=192000,asetrate={speed},aresample=48000"] if speed != 192000 else ["aresample=48000"]
    shift = m["offset"] * 192000 / speed
    if shift > 0:
        chain.append(f"atrim=start={shift:.5f},asetpts=PTS-STARTPTS")
    elif shift < 0:
        chain.append(f"adelay=delays={-shift * 1000:.2f}:all=1")
    chain.append(f"apad,atrim=end={length:.5f}")
    part = out.with_name(out.stem + ".part.mov")
    r = subprocess.run([tool("ffmpeg"), "-v", "error", "-nostdin", "-y", "-i", str(clip), "-i", str(mic),
                        "-filter_complex", f"[1:a:0]{','.join(chain)}[mic]",
                        "-map", "0:v:0", "-map", "[mic]", "-map", "0:a:0?", "-c:v", "copy", "-c:a:0", "pcm_s24le",
                        "-c:a:1", "copy", "-map_metadata", "0",
                        "-metadata:s:a:0", "handler_name=Microphone", "-metadata:s:a:1", "handler_name=Camera",
                        "-disposition:a:0", "default", "-disposition:a:1", "0", str(part)],
                       capture_output=True, text=True)
    if r.returncode:
        part.unlink(missing_ok=True)
        raise RuntimeError("the video could not be put together: " + r.stderr.strip()[-300:])
    got = probe(part)["duration"]
    if abs(got - length) > 0.5:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"the finished video is {got:.1f} s long but the clip is {length:.1f} s")
    os.replace(part, out)
