"""core/station.py — the link between a film station (the node on a computer with the
microphone and the camera) and the Film page.

The station only makes outgoing calls, to the dashboard (the same sign-in as the
teleprompter, because this state lives in the dashboard's process): each one brings its state (camera, microphone,
takes, a small picture of what the camera sees) and takes away the buttons pressed on
the Film page since the last one. While somebody has the Film page open the station
calls about once a second, otherwise rarely. Nothing is stored: a restart forgets it.
"""
from __future__ import annotations

import asyncio
import time
from collections import deque

COMMANDS = ("record", "stop", "mic", "folder", "script", "retry", "sound_only", "camera", "step", "forget", "again")
ON_FOR = 25             # no call for this long: the station is off
WATCHED_FOR = 8         # the Film page asked this recently: somebody is looking


class Station:
    def __init__(self) -> None:
        self.seq = int(time.time() * 1000)
        self.queue: deque[dict] = deque(maxlen=40)
        self.status: dict = {}
        self.frame = ""                         # the camera's picture, a small JPEG as base64
        self.seen = 0.0
        self._waiting: set[asyncio.Event] = set()

    def send(self, cmd: str, value: str = "") -> int:
        if cmd not in COMMANDS:
            raise ValueError(f"unknown button {cmd!r}")
        self.seq += 1
        self.queue.append({"seq": self.seq, "cmd": cmd, "value": value[:400], "ts": time.time()})
        for ev in self._waiting:
            ev.set()
        return self.seq

    async def sync(self, status: dict, frame: str, after: int, watched: bool) -> dict:
        """The station reports and waits for buttons: up to a second while watched, else ten."""
        self.status, self.seen = status, time.time()
        camera = status.get("camera")
        if frame or not (isinstance(camera, dict) and camera.get("picture")):
            self.frame = frame
        if after >= 0 and self.seq <= after:
            ev = asyncio.Event()
            self._waiting.add(ev)
            try:
                await asyncio.wait_for(ev.wait(), 1.0 if watched else 10.0)
            except asyncio.TimeoutError:
                pass
            finally:
                self._waiting.discard(ev)
        # A press older than a quarter minute must not start a recording by surprise.
        fresh = [c for c in self.queue if c["seq"] > after >= 0 and time.time() - c["ts"] < 15]
        return {"seq": self.seq, "commands": fresh}

    def on(self) -> bool:
        return time.time() - self.seen < ON_FOR


class Stations:
    def __init__(self) -> None:
        self.by_machine: dict[str, Station] = {}
        self.looked = 0.0

    def get(self, machine: str) -> Station:
        return self.by_machine.setdefault(machine, Station())

    def watched(self) -> bool:
        return time.time() - self.looked < WATCHED_FOR

    def view(self) -> list[dict]:
        """For the Film page. Asking counts as looking."""
        self.looked = time.time()
        return [{"machine": m, "on": s.on(), **(s.status if s.on() else {}), "frame": s.frame if s.on() else ""}
                for m, s in sorted(self.by_machine.items())]


ALL = Stations()
