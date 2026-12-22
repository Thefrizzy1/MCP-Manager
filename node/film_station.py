#!/usr/bin/env python3
"""Film station: one button records the microphone and the camera and starts the teleprompter; afterwards
the clip is imported, lined up with the microphone and delivered to the video's folder as one file.

    python3 film_station.py --videos "/Volumes/SHARE/Videos" --plutus HOST:8766     run (settings are remembered)
    python3 film_station.py --links                                               addresses for Stream Deck buttons

With the camera on USB and Canon's EOS Utility showing its live view, Record starts the camera as well. Without
that, press record on the camera yourself. The clip is taken from the folder EOS Utility downloads to, or from the
memory card in a reader. The station never deletes or changes anything on the camera, the card or the share.

The teleprompter needs a Plutus sign-in, kept in the macOS keychain:
    security add-generic-password -s plutus-film -a USERNAME -w
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import film_sync  # noqa: E402
import plutus_node  # noqa: E402

PORT = 8798
HOME_DIR = Path.home() / "Library/Application Support/PlutusFilm"
TAKES = Path.home() / "Movies/Film Station"
CLIPS = (".mp4", ".mov")
KEYCHAIN = "plutus-film"


# ── settings ────────────────────────────────────────────────────────────────
class Settings:
    def __init__(self, folder: Path) -> None:
        self.path = folder / "settings.json"
        try:
            self.data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.data = {}
        if not self.data.get("key"):
            self.set(key=secrets.token_urlsafe(18))

    def get(self, name: str, default=""):
        return self.data.get(name, default)

    def set(self, **values) -> None:
        self.data.update(values)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2))
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)


# ── microphone ──────────────────────────────────────────────────────────────
def helper() -> str:
    """film_mic, built from film_mic.swift. ffmpeg's macOS input loses pieces of sound, so it is not used for recording."""
    own = os.environ.get("FILM_MIC") or str(Path(__file__).resolve().parent / "film_mic")
    if not os.access(own, os.X_OK):
        raise RuntimeError("the recorder is not built yet: run node/build_film_app.sh")
    return own


def microphones() -> list[str]:
    try:
        r = subprocess.run([helper(), "list"], capture_output=True, text=True, timeout=10)
    except (RuntimeError, subprocess.TimeoutExpired):
        return []
    return [x for x in r.stdout.splitlines() if x.strip()]


class Mic:
    """One microphone, uncompressed into a WAV file; without a file it only shows the level."""

    def __init__(self, name: str, path: Path | None = None) -> None:
        self.name, self.path, self.error = name, path, ""
        self.now = (0, -120.0, -120.0)      # number, loudness, peak
        self.news = threading.Condition()
        self.ready = threading.Event()
        what = ["record", name, str(path)] if path else ["listen", name]
        self.proc = subprocess.Popen([helper(), *what], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.proc.stdout:
            word, _, rest = line.strip().partition(" ")
            if word == "level":
                loud, _, peak = rest.partition(" ")
                with self.news:
                    self.now = (self.now[0] + 1, float(loud), float(peak or loud))
                    self.news.notify_all()
            elif word == "started":
                self.ready.set()
            elif word == "error":
                self.error = rest
        self.ready.set()

    def wait(self) -> None:
        # The first time, macOS asks whether the microphone may be used.
        self.ready.wait(60)
        if self.error or not self.alive() or not self.ready.is_set():
            self.stop()
            raise RuntimeError(f"the microphone did not start: {self.error or 'no answer'}")

    def alive(self) -> bool:
        return self.proc.poll() is None

    def stop(self) -> None:
        if self.alive():
            try:
                self.proc.stdin.write("stop\n")
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()

    def next(self, after: int) -> tuple[int, float, float]:
        """The newest level, waiting for one newer than ``after``."""
        with self.news:
            if self.now[0] == after:
                self.news.wait(0.5)
            return self.now


# ── camera through EOS Utility ──────────────────────────────────────────────
class Camera:
    """Canon's EOS Utility holds the camera, shows its picture and downloads clips; film_eos presses its record button."""

    def __init__(self) -> None:
        self.state, self.model, self.why = "closed", "", ""
        self.frame, self.number, self.watched = b"", 0, 0.0
        self.picture = "off"                # off, on, no window, not allowed
        self.news = threading.Condition()
        self.cable, self.feed = False, ""   # on USB; the video device Canon's webcam service offers
        self._seen = 0.0
        self.busy = False                   # clips are being taken off the camera: EOS Utility must stay away

    def _tool(self, name: str) -> str:
        """A helper program: the one next to these scripts when there is one (it is the newer), else the app's own."""
        beside = Path(__file__).resolve().parent / name
        return str(beside) if os.access(beside, os.X_OK) else os.environ.get(name.upper()) or str(beside)

    def plugged(self) -> None:
        """Is the camera on the cable, and does Canon's webcam service show it as a video device?"""
        if time.time() - self._seen < 3:
            return
        self._seen = time.time()
        try:
            usb = subprocess.run(["ioreg", "-p", "IOUSB"], capture_output=True, text=True, timeout=8).stdout
            self.cable = "Canon" in usb
            names = subprocess.run([self._tool("film_cam"), "list"], capture_output=True, text=True, timeout=8).stdout.splitlines()
            self.feed = next((n for n in names if re.search(r"\bEOS\b|Canon", n)), "")
        except (OSError, subprocess.TimeoutExpired):
            self.feed = ""

    def _do(self, what: str) -> dict:
        try:
            return json.loads(subprocess.run([self._tool("film_eos"), what], capture_output=True, text=True, timeout=15).stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return {"state": "closed"}

    def claim(self) -> None:
        """Take the camera for EOS Utility. macOS's own camera service (ptpcamerad, which Image Capture, Photos and
        Lightroom's import use) grabs a camera the moment it is plugged in and does not give it up when asked, so EOS
        Utility 3 opens, finds no camera and closes again. Ended, it lets go; macOS starts it again by itself."""
        subprocess.run(["pkill", "-9", "ptpcamerad"], capture_output=True)
        subprocess.run(["open", "-g", "-b", "com.canon.EOS-Utility-3"], capture_output=True)

    def prepare(self) -> str:
        """One step towards a camera that Record can start: EOS Utility holding it, its live view open."""
        if self.busy:
            return self.state
        self._seen = 0.0
        state = self.look()
        if state == "ready" or not self.cable:
            return state
        if state == "closed" or not self.model:     # EOS Utility is not there, or has no camera
            self.claim()
        elif state == "no live view":
            if self._do("open").get("state") == "busy":
                self.look()
                self.state = "busy"
                self.why = ("The camera is busy or asleep, so EOS Utility cannot open its live view. On the camera: "
                            "half-press the shutter button, leave the menu or playback, and stop a recording that is running.")
                return self.state
        return self.look()

    def release(self) -> None:
        """EOS Utility lets go of the camera, so macOS can read the clips off it. It asks before quitting when
        asked nicely, so it is ended; nothing is lost, it holds no unsaved work."""
        for _ in range(12):
            if subprocess.run(["pgrep", "-f", "EOS Utility 3.app/Contents/MacOS"], capture_output=True).returncode != 0:
                break
            subprocess.run(["pkill", "-f", "EOS Utility 3.app/Contents/MacOS"], capture_output=True)
            time.sleep(0.7)
        self.state, self.model = "closed", ""

    def clips(self) -> list[dict]:
        """The movies on the camera, oldest first: name, size, made. EOS Utility must have let go."""
        r = subprocess.run([self._tool("film_fetch"), "list"], capture_output=True, text=True, timeout=90)
        rows = []
        for line in r.stdout.splitlines():
            if line.startswith("error "):
                raise RuntimeError(line[6:])
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
        return sorted(rows, key=lambda x: x["name"])

    def pull(self, names: list[str], to: Path, progress=None) -> list[str]:
        """Copy these movies from the camera into a folder. Returns the names that arrived."""
        p = subprocess.Popen([self._tool("film_fetch"), "get", str(to), *names], stdout=subprocess.PIPE, text=True)
        got = []
        for line in p.stdout:
            word, _, rest = line.strip().partition(" ")
            if word == "got":
                got.append(rest)
            elif word == "progress" and progress:
                name, _, pct = rest.rpartition(" ")
                progress(name, int(pct or 0))
            elif word == "error":
                p.wait()
                raise RuntimeError(rest)
        p.wait()
        return got

    def look(self) -> str:
        self.plugged()
        d = self._do("status")
        self.state, self.model, self.why = d["state"], d.get("model", ""), d.get("says", "")
        return self.state

    def press(self) -> None:
        d = self._do("press")
        if d["state"] != "pressed":
            raise RuntimeError(d.get("says") or f"EOS Utility: {d['state']}")

    def film(self) -> None:
        """Keep the live view coming while somebody looks."""
        own = self._tool("film_eos")
        while True:
            if time.time() - self.watched > 4 or (self.state == "closed" and not self.feed):
                self.picture, self.frame = "off", b""
                time.sleep(0.3)
                continue
            try:
                # Canon's webcam service gives the picture directly; otherwise it is read off EOS Utility's live view.
                what = [self._tool("film_cam"), "view", self.feed] if self.feed else [own, "view"]
                p = subprocess.Popen(what, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            except OSError:
                return
            while time.time() - self.watched < 4:
                head = p.stdout.read(4)
                if len(head) < 4:
                    break
                body = p.stdout.read(struct.unpack(">I", head)[0])
                with self.news:
                    self.frame, self.number, self.picture = body, self.number + 1, "on"
                    self.news.notify_all()
            p.stdin.close()
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            p.stdout.close()
            self.frame = b""
            self.picture = {5: "not allowed"}.get(p.returncode, "no window")
            time.sleep(1.5)

    def next(self, after: int) -> tuple[int, bytes]:
        self.watched = time.time()
        with self.news:
            if self.number == after:
                self.news.wait(1.0)
            return self.number, self.frame

    def show(self) -> None:
        if self.state == "not allowed":
            self._do("ask")
            return
        if self.picture == "not allowed":
            self._do("ask view")
            return
        if self.state == "no live view" and self.model and self._do("open")["state"] == "opened":
            return
        self.claim()


def canon_folder() -> Path | None:
    """Where EOS Utility saves what it downloads."""
    r = subprocess.run(["defaults", "read", "com.canon.EOS-Utility-3", "kEOSSaveFolderPath"], capture_output=True, text=True)
    return Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None


# ── teleprompter ────────────────────────────────────────────────────────────
class Prompter:
    def __init__(self, host: str) -> None:
        self.host, self.state, self.title = host, "off", ""
        self._login = None
        self._again = 0.0
        self.screen: dict = {}
        self.uploads: list[dict] = []

    def login(self) -> str:
        if self._login is None:
            meta = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN], capture_output=True, text=True).stdout
            user = re.search(r'"acct"<blob>="(.*)"', meta)
            word = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN, "-w"], capture_output=True, text=True)
            self._login = base64.b64encode(f"{user[1]}:{word.stdout.rstrip(chr(10))}".encode()).decode() \
                if user and word.returncode == 0 else ""
        return self._login

    def sign_in(self, user: str, word: str) -> None:
        """Try it at Plutus first; only a login that works goes into the keychain."""
        if not re.fullmatch(r"[\w.@+-]{1,80}", user) or not word:
            raise ValueError("fill in your Plutus name and password")
        before, self._login = self._login, base64.b64encode(f"{user}:{word}".encode()).decode()
        try:
            self.call("")
        except urllib.error.HTTPError as e:
            self._login = before
            raise ValueError("Plutus is locked for a while after too many tries" if e.code == 429 else
                             "Plutus does not accept this name and password") from e
        except OSError as e:
            self._login = before
            raise RuntimeError("Plutus does not answer") from e
        # Through stdin, so the password never shows in the list of running programs.
        subprocess.run(["security", "-i"], input=f"add-generic-password -U -s {KEYCHAIN} -a {user} -X {word.encode().hex()}\n",
                       capture_output=True, text=True)
        self._again = 0.0
        self.check()

    def call(self, path: str, body: dict | None = None, raw: tuple[bytes, str] | None = None, wait: int = 0) -> dict:
        """A call to the dashboard. Paths are the teleprompter's unless they start with /api/."""
        data, kind = raw or (json.dumps(body).encode() if body is not None else None, "application/json")
        url = f"http://{self.host}{path}" if path.startswith("/api/") else f"http://{self.host}/api/v1/prompter{path}"
        req = urllib.request.Request(url, data, {"Authorization": f"Basic {self.login()}", "Content-Type": kind})
        with urllib.request.urlopen(req, timeout=wait or (30 if raw else 5)) as r:
            return json.load(r)

    def upload(self, name: str, data: bytes, video: str = "") -> str:
        """Hand a script to Plutus, which turns Word and PDF into text. Returns its id there."""
        edge = secrets.token_hex(16)
        clean = re.sub(r'[\r\n"\\/]', "_", name)
        body = (f'--{edge}\r\nContent-Disposition: form-data; name="job"\r\n\r\n{video}\r\n'
                f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{clean}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{edge}--\r\n".encode()
        try:
            return self.call("/upload", raw=(body, f"multipart/form-data; boundary={edge}"))["id"]
        except urllib.error.HTTPError as e:
            try:
                why = json.load(e).get("detail")
            except ValueError:
                why = ""
            raise RuntimeError(str(why or f"Plutus refused the script ({e.code})")) from e

    def show(self, source: str) -> None:
        self.call("/command", {"cmd": "load", "source": source})
        self._again = 0.0

    def check(self) -> None:
        if not self.host:
            self.state = "not set"
        elif not self.login():
            self.state, self._login = "sign in", None
        elif time.time() >= self._again:
            try:
                got = self.call("")
                screen, self.uploads = got["screen"], got.get("uploads", [])
                self.screen = screen
                self.state, self.title = ("ready" if screen.get("on") else "closed"), screen.get("title", "")
            except urllib.error.HTTPError as e:
                self.state, self._login = "sign in", None
                # Plutus locks a computer out after repeated wrong passwords.
                self._again = time.time() + (600 if e.code in (401, 429) else 30)
            except (OSError, ValueError, KeyError):
                self.state, self._again = "away", time.time() + 10

    def send(self, *cmds: str) -> None:
        for cmd in cmds:
            self.call("/command", {"cmd": cmd})


# What happens around a take. Each can be switched off; all are on unless set otherwise.
STEPS = {"camera": "Start and stop the camera with Record", "fetch": "Fetch the clip from the camera",
         "sync": "Line the microphone up with the clip", "words": "Write a transcript"}


# ── takes ───────────────────────────────────────────────────────────────────
class Station:
    def __init__(self, settings: Settings, takes: Path = TAKES, camera: Camera | None = None, volumes: Path = Path("/Volumes"),
                 canon: Path | None = None) -> None:
        self.settings, self.takes, self.volumes, self.canon = settings, takes, volumes, canon
        self.camera = camera or Camera()
        self.prompter = Prompter(settings.get("plutus"))
        self.mic: Mic | None = None
        self.make_mic = Mic
        self.ear: Mic | None = None         # level meter while not recording
        self.looked = 0.0
        self.current: dict | None = None
        self.notes: list[str] = []
        self.lock = threading.RLock()
        self.importing = threading.Lock()
        self.awake: subprocess.Popen | None = None
        self._tried: dict[str, str] = {}
        self._card: tuple[float, list[Path]] = (0.0, [])
        self.plutus = "off"                 # the link to the Film page: off, on, away
        self._mics: tuple[float, list[str]] = (0.0, [])
        self.expire(restart=True)
        for t in self.list():               # a take cut off by a restart is still worth finishing
            if t["state"] == "recording":
                self.save({**t, "state": "waiting", "note": "The station stopped during this take."})
            elif t["state"] not in ("done", "waiting"):
                self.save({**t, "state": "waiting"})

    def does(self, step: str, take: dict | None = None) -> bool:
        """Is this step on? A take keeps the switches it was recorded with: changing them later
        (for a voice-over, say) must not change what happens to a take that is still waiting."""
        chosen = (take or {}).get("steps") or self.settings.get("steps", {})
        return bool({**dict.fromkeys(STEPS, True), **chosen}.get(step, True))

    def blocked(self) -> str:
        """Why Record cannot be pressed now, or '' when it can. The camera only counts when Record is to start it."""
        name = self.settings.get("mic")
        if not name:
            return "Choose a microphone."
        now = time.time()
        if now - self._mics[0] > 3:
            self._mics = (now, microphones())
        if name not in self._mics[1]:
            return f"{name} is not connected."
        if self.does("camera"):
            if self.camera.busy:
                return "The last take is being read off the camera. Record is free again in a moment."
            self.camera.plugged()
            if not (self.camera.cable or self.camera.feed or self.camera.state not in ("closed",)):
                return "The camera is not connected. Switch it on and plug it in."
            if self.camera.state == "busy":
                return self.camera.why
            if self.lightroom() and self.camera.state != "ready":
                return "Lightroom is open and takes the camera. Close Lightroom, then Record works."
        if self.settings.get("video") not in self.videos():
            return "Choose the video's folder (is the share connected?)."
        return ""

    def lightroom(self) -> bool:
        return subprocess.run(["pgrep", "-x", "Adobe Lightroom Classic"], capture_output=True).returncode == 0

    def forget(self, tid: str) -> None:
        """Throw a take away: a bad one that should not be exported. Only what is on this Mac; nothing on the NAS."""
        take = self.load(tid)
        if self.current and self.current["id"] == tid:
            raise RuntimeError("this take is still recording")
        if take["state"] not in ("waiting", "done"):
            raise RuntimeError("this take is being exported; wait until it is through")
        for d in take.get("done", []):          # what it put in the video's folder goes too: the take is gone for good
            made = Path(d["file"])
            for extra in (made, made.with_suffix(".srt"), made.with_suffix(".txt")):
                try:
                    extra.unlink()
                except OSError:
                    pass
        shutil.rmtree(self.folder(tid))

    def again(self, tid: str) -> None:
        """Export a finished take once more, from the clip that is still on the camera."""
        take = self.load(tid)
        if take["state"] != "done":
            return self.retry(tid)
        if not (self.folder(tid) / "mic.wav").is_file():
            raise RuntimeError("this take's microphone recording is not on this Mac any more, so it cannot be exported again. The exported file is in the video's folder.")
        self.save({**take, "state": "waiting", "done": [], "covered": 0.0, "until": 0.0, "note": "", "pulled": False})
        self.retry(tid)

    def expire(self, restart: bool = False) -> None:
        """Finished takes are only a reminder of what was just exported: a day later, or when the station
        starts again, they are gone from the list and from this Mac. The exported videos are not touched."""
        for t in self.list():
            done_at = t.get("done_at") or t.get("started", 0)
            if t["state"] == "done" and (restart or time.time() - done_at > 24 * 3600):
                shutil.rmtree(self.folder(t["id"]), ignore_errors=True)

    def tidy(self, take: dict) -> None:
        """Everything of this take is on the NAS: the working copies here are not kept."""
        folder = self.folder(take["id"])
        # The clip copies go at once (they are the big ones, and the camera still has them). The microphone
        # recording stays until the take expires, a day at most: it is what "Export again" needs.
        for p in folder.iterdir():
            if p.name not in ("take.json", "mic.wav"):
                try:
                    p.unlink()
                except OSError:
                    pass
        # The small notes of finished takes are what the list shows; only the newest are kept.
        for old in [t for t in self.list() if t["state"] == "done"][12:]:
            shutil.rmtree(self.folder(old["id"]), ignore_errors=True)

    def camera_ready(self, wait: float = 25.0) -> bool:
        """EOS Utility with its live view is what starts the camera. Open it if it is not there, and give it a moment."""
        end = time.time() + wait
        while True:
            if self.camera.prepare() in ("ready", "blocked", "not allowed") or time.time() >= end:
                break
            time.sleep(1.5)
        return self.camera.state == "ready"

    # storage
    def folder(self, tid: str) -> Path:
        if not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d-\d\d-\d\d", tid):
            raise ValueError("no such take")
        return self.takes / tid

    def save(self, take: dict) -> dict:
        path = self.folder(take["id"]) / "take.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(take, indent=2))
        os.replace(tmp, path)
        return take

    def load(self, tid: str) -> dict:
        return json.loads((self.folder(tid) / "take.json").read_text())

    def list(self) -> list[dict]:
        out = []
        for p in sorted(self.takes.glob("*/take.json"), reverse=True)[:60]:
            try:
                out.append(json.loads(p.read_text()))
            except (OSError, ValueError):
                pass
        return out

    def videos(self) -> list[str]:
        root = Path(self.settings.get("videos") or "/nonexistent")
        try:
            return sorted((p.name for p in root.iterdir() if p.is_dir() and p.name[:1] not in "._"), reverse=True)
        except OSError:
            return []

    def scripts(self) -> dict:
        """What can go on the teleprompter: documents in the video's folder, and what Plutus already has."""
        job = Path(self.settings.get("videos") or "/nonexistent") / (self.settings.get("video") or "-")
        try:
            files = [p for p in job.iterdir() if p.suffix.lower() in (".txt", ".md", ".pdf", ".docx") and p.name[:1] != "."]
            files.sort(key=lambda p: (not re.search(r"teleprompt|read.?off|film", p.name, re.I), not re.search("script", p.name, re.I),
                                      -p.stat().st_mtime))
        except OSError:
            files = []
        return {"files": [p.name for p in files], "uploads": [{"id": u["id"], "name": u["name"]} for u in self.prompter.uploads[:30]]}

    def send_script(self, source: str) -> None:
        kind, _, ref = source.partition(":")
        if kind == "file":
            if ref not in self.scripts()["files"]:
                raise ValueError("that script is not in the video's folder any more")
            path = Path(self.settings.get("videos")) / self.settings.get("video") / ref
            mark, sent = f"{path}|{path.stat().st_mtime}", dict(self.settings.get("sent", {}))
            # The same unchanged file is not uploaded twice.
            if sent.get(mark) not in [u["id"] for u in self.prompter.uploads]:
                sent[mark] = self.prompter.upload(ref, path.read_bytes(), self.settings.get("video"))
                self.settings.set(sent=dict(list(sent.items())[-50:]))
            ref = sent[mark]
        elif kind != "upload":
            raise ValueError("choose a script first")
        self.prompter.show(f"upload:{ref}")
        self.prompter.check()

    # recording
    def start(self) -> dict:
        with self.lock:
            if self.current:
                raise RuntimeError("already recording")
            video, name = self.settings.get("video"), self.settings.get("mic")
            if self.does("camera"):
                self.camera.look()              # fresh, not what the watch saw a few seconds ago
            why = self.blocked()
            if why:
                raise RuntimeError(why)
            if not name:
                raise RuntimeError("choose a microphone first")
            if video not in self.videos():
                raise RuntimeError("choose a video first (is the share connected?)")
            if shutil.disk_usage(self.takes.parent).free < 20e9:
                raise RuntimeError("less than 20 GB is free on this computer")
            tid = time.strftime("%Y-%m-%d %H-%M-%S")
            folder = self.folder(tid)
            folder.mkdir(parents=True)
            self.notes = []
            try:
                mic = self.make_mic(name, folder / "mic.wav")
                mic.wait()
            except RuntimeError:
                shutil.rmtree(folder, ignore_errors=True)
                raise
            self.mic = mic
            take = {"id": tid, "video": video, "state": "recording", "started": time.time(), "usb": False, "note": "",
                    "steps": {k: self.does(k) for k in STEPS},
                    "before": [c.name for c in self.card_clips()], "done": [], "progress": 0}
            if self.does("camera"):
                # Picture and sound belong together: when the camera does not start, nothing is recorded at all,
                # rather than a take with a voice and no picture that only shows later.
                why = ""
                if self.camera_ready():
                    try:
                        self.camera.press()
                        take["usb"] = True
                    except RuntimeError as e:
                        why = str(e)
                else:
                    why = {"closed": "EOS Utility did not open or does not see the camera",
                           "no live view": "EOS Utility's live view did not open",
                           "not allowed": "Plutus may not press EOS Utility's buttons yet (allow Accessibility in System Settings)",
                           "busy": "the camera is busy or asleep (half-press its shutter button, leave its menu)",
                           "blocked": self.camera.why or "the camera cannot record now (is a card in it?)"}.get(self.camera.state, self.camera.why or "unknown reason")
                if why:
                    mic.stop()
                    self.mic = None
                    shutil.rmtree(folder, ignore_errors=True)
                    raise RuntimeError(f"The camera did not start: {why}. Nothing was recorded.")
            self.current = self.save(take)
            self.awake = subprocess.Popen(["caffeinate", "-dims"]) if shutil.which("caffeinate") else None
        self._prompt("restart", "play")
        return take

    def stop(self) -> dict:
        self._prompt("pause")
        with self.lock:
            take = self.current
            if not take:
                raise RuntimeError("nothing is recording")
            # The camera stops first, so the microphone covers the whole clip.
            if take["usb"]:
                try:
                    self.camera.press()
                except RuntimeError as e:
                    self.notes.append(f"The camera did not stop ({e}). Stop it on the camera.")
            self.mic.stop()
            if self.awake:
                self.awake.terminate()
                self.awake.wait()
            take["seconds"] = round(time.time() - take["started"], 1)
            take["state"] = "waiting"
            self.current, self.mic = None, None
            self.notes = [n for n in self.notes if "did not stop" in n or "stopped" in n]
            self.save(take)
        threading.Thread(target=self.work, daemon=True).start()
        return take

    def _prompt(self, *cmds: str) -> None:
        if self.prompter.state in ("ready", "closed"):
            try:
                self.prompter.send(*cmds)
            except (OSError, ValueError) as e:
                self.notes.append(f"The teleprompter did not answer ({e}).")

    # importing
    def from_camera(self, take: dict, used: set[str]) -> list[tuple[str, Path]]:
        """Take the clips that could be this take's off the camera, over the cable, into the take's folder.
        Which ones: those that were not on the camera the last time it was read; the very first time, its
        newest three. The sound then decides which of them is the take."""
        cam, folder = self.camera, self.folder(take["id"])
        cam.plugged()
        if not cam.cable:
            return []
        cam.busy = True
        try:
            take.update(state="importing", progress=0, note="")
            self.save(take)
            cam.release()
            rows = cam.clips()
            known = set(self.settings.get("clips_seen", []))
            new = [r["name"] for r in rows if r["name"] not in used and (r["name"] not in known if known else True)]
            if not new or not known:
                new = [r["name"] for r in rows if r["name"] not in used][-3:]
            new = new[-4:]

            def show(_name: str, pct: int) -> None:
                if pct != take["progress"]:
                    take["progress"] = pct
                    self.save(take)
            got = cam.pull(new, folder, show) if new else []
            self.settings.set(clips_seen=[r["name"] for r in rows][-600:])
            return [(n, folder / n) for n in got]
        finally:
            cam.busy = False

    def card_clips(self) -> list[Path]:
        when, found = self._card
        if time.time() - when > 3:
            found = self._look()
            self._card = (time.time(), found)
        return found

    def _look(self) -> list[Path]:
        found = list(self.volumes.glob("*/DCIM/*/*"))
        if self.canon:
            # EOS Utility puts them there or in a folder per day; one still being downloaded keeps changing.
            found += [p for g in ("*", "*/*") for p in self.canon.glob(g)
                      if p.suffix.lower() in CLIPS and time.time() - p.stat().st_mtime > 8 and p.stat().st_ctime > time.time() - 7 * 86400]
        return [p for p in found if p.suffix.lower() in CLIPS and not p.name.startswith(".")]

    def work(self) -> None:
        """Finish every waiting take whose clip can be reached. One at a time."""
        if not self.importing.acquire(blocking=False):
            return
        try:
            for take in reversed(self.list()):
                if take["state"] != "waiting" or self.current:
                    continue
                try:
                    self.finish(take)
                except Exception as e:  # noqa: BLE001 - shown on the take
                    self.save({**take, "state": "waiting", "note": str(e)})
        finally:
            self.importing.release()

    def finish(self, take: dict) -> None:
        folder = self.folder(take["id"])
        mic = folder / "mic.wav"
        if not self.does("fetch", take):        # no clip wanted: the voice itself is the take
            self._voice(take)
            return
        mic_len = film_sync.probe(mic)["duration"]
        used = {d["clip"] for t in self.list() for d in t["done"]}
        fresh = [(p.name, p) for p in self.card_clips() if p.name not in take["before"] and p.name not in used]
        if not fresh and not take.get("pulled"):
            # No card in a reader, nothing downloaded by hand: read the camera itself. Once per take by itself
            # (it takes the camera away from EOS Utility for a moment); "Export this take" tries again.
            take["pulled"] = True               # kept with the take, so a restart does not read the camera again
            self.save(take)
            try:
                fresh = self.from_camera(take, used)
                if not fresh and self.camera.cable:
                    take.update(state="waiting", progress=0, note="There is no new clip on the camera for this take.")
                    self.save(take)
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
                take.update(state="waiting", progress=0, note=f"The clip could not be taken off the camera ({e}).")
                self.save(take)
                return
        # Looking again at the same clips gives the same answer.
        seen = json.dumps(sorted({n for n, _ in fresh}))
        if not fresh or self._tried.get(take["id"]) == seen:
            return
        self._tried[take["id"]] = seen

        def far(item: tuple[str, Path]) -> float:
            try:
                return abs(film_sync.probe(item[1])["duration"] - mic_len)
            except ValueError:
                return 1e9
        covered, names, last = float(take.get("covered", 0.0)), set(), float(take.get("until", 0.0))
        for name, source in sorted(fresh, key=far):
            if covered > 0.85 * mic_len:
                break
            if name in names:
                continue
            take.update(state="importing", progress=0, note="")
            self.save(take)
            clip = folder / name
            try:
                self._copy(source, clip, take)
                length = film_sync.probe(clip)["duration"]
            except (OSError, ValueError, RuntimeError) as e:
                clip.unlink(missing_ok=True)
                self._tried.pop(take["id"], None)
                take["note"] = f"{name} could not be imported ({e})."
                continue
            take.update(state="syncing", progress=0)
            self.save(take)
            m = film_sync.match(clip, mic)
            if not m["ok"]:
                clip.unlink()               # our copy only; the original stays on the card
                continue
            names.add(name)
            covered += max(0.0, min(mic_len, m["offset"] + length) - max(0.0, m["offset"]))
            last = max(last, m["offset"] + length)
            take.update(covered=round(covered, 1), until=round(last, 1))
            take.update(state="delivering", progress=0)
            self.save(take)
            if self.does("sync", take):
                made = folder / f"{take['id']} {Path(name).stem}.mov"
                film_sync.combine(clip, mic, m, made)
                to = self.deliver(made, take)
                made.unlink()               # the clip and the mic recording stay here
            else:                           # switched off: the clip as it is, and the microphone beside it
                to = self.deliver(clip, take, f"{take['id']} {name}")
                self.deliver(mic, take, f"{take['id']} {Path(name).stem} mic.wav")
            done = {"clip": name, "file": str(to), "spread_ms": m["spread_ms"]}
            take["done"].append(done)
            if self.does("words", take):
                take.update(state="transcribing", progress=0)
                self.save(take)
                done["words"] = self.write_words(mic, to, start=max(0.0, m["offset"]), length=length)
            self.save(take)
        # The microphone starts before the camera and stops after it, so some uncovered sound at both ends is
        # normal. A minute of voice after the last clip ends means the camera went on into another clip.
        whole = covered > 0.85 * mic_len or last >= mic_len - 60
        if take["done"] and not whole:
            # The camera split the take over several clips and not all are here yet, or it stopped early.
            # What is here is delivered; the working copies stay, so the rest can still be lined up.
            take["note"] = take["note"] or "Only part of this take has a clip so far. Export again when the rest is on the camera."
        # One file per take on the NAS: the synced video holds the microphone as its first sound track, so the
        # microphone recording is not kept beside it, and nothing of a finished take stays on this Mac.
        take["tidy"] = bool(take["done"] and whole)
        take.update(state="done" if take["done"] and whole else "waiting", progress=0, done_at=time.time())
        if not take["done"] and not take["note"]:
            take["note"] = "None of the new clips has the same sound as this take."
        self.save(take)
        if take.get("tidy"):
            self.tidy(take)

    def write_words(self, sound: Path, beside: Path, start: float = 0.0, length: float = 0.0) -> str:
        """What was said, as .srt and .txt next to the delivered file. '' when it could not be made:
        a missing transcript never holds a take up."""
        tool = os.environ.get("FILM_WORDS") or str(Path(__file__).resolve().parent / "film_words")
        try:
            r = subprocess.run([tool, str(sound), self.settings.get("language") or "en-US"], capture_output=True, text=True, timeout=3600)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        rows = []
        for line in r.stdout.splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            a, b = d["start"] - start, d["end"] - start     # the file starts where the clip starts
            if b > 0 and (not length or a < length):
                rows.append((max(0.0, a), b, d["text"]))
        if not rows:
            return ""

        def stamp(t: float) -> str:
            ms = int(round(t * 1000))
            return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
        try:
            beside.with_suffix(".srt").write_text("".join(f"{i}\n{stamp(a)} --> {stamp(b)}\n{t}\n\n" for i, (a, b, t) in enumerate(rows, 1)))
            beside.with_suffix(".txt").write_text("\n".join(t for _, _, t in rows) + "\n")
        except OSError:
            return ""
        return beside.with_suffix(".srt").name

    def _copy(self, source: Path, to: Path, take: dict) -> None:
        size, got, shown = source.stat().st_size, 0, 0
        if to.exists() and to.stat().st_size == size:
            return                          # copied before something later went wrong
        with open(source, "rb") as a, open(to, "wb") as b:
            while chunk := a.read(8 << 20):
                b.write(chunk)
                got += len(chunk)
                if got * 100 // size > shown:
                    shown = take["progress"] = got * 100 // size
                    self.save(take)
            b.flush()
            os.fsync(b.fileno())
        if to.stat().st_size != size:
            raise OSError("the copy is not complete")

    def deliver(self, made: Path, take: dict, name: str = "") -> Path:
        job = Path(self.settings.get("videos")) / take["video"]
        if not job.is_dir():
            raise RuntimeError("the video's folder is not there. Connect the share, then press Try again.")
        folder = job / "recordings"
        folder.mkdir(exist_ok=True)
        name = Path(name or made.name)
        to, n = folder / name, 2
        while to.exists():
            to, n = folder / f"{name.stem} ({n}){name.suffix}", n + 1
        part = to.with_name("." + to.name + ".part")
        try:
            self._copy(made, part, take)
            os.rename(part, to)
        except OSError:
            part.unlink(missing_ok=True)
            raise
        return to

    def sound_only(self, tid: str) -> None:
        """A voice-over has no clip: the microphone recording itself goes to the video's folder."""
        if not self.importing.acquire(blocking=False):
            raise RuntimeError("another take is being imported; try again in a moment")
        try:
            take = self.load(tid)
            if take["state"] != "waiting":
                raise RuntimeError("this take is not waiting for a clip")
            self._voice(take)
        finally:
            self.importing.release()

    def _voice(self, take: dict) -> None:
        """Deliver a take's microphone recording as the take. The caller holds ``importing``."""
        tid = take["id"]
        take.update(state="delivering", progress=0, note="")
        self.save(take)
        try:
            to = self.deliver(self.folder(tid) / "mic.wav", take, f"{tid} voice.wav")
        except (OSError, RuntimeError) as e:
            self.save({**take, "state": "waiting", "note": str(e)})
            raise
        done = {"clip": "", "file": str(to)}
        take["done"].append(done)
        if self.does("words", take):
            self.save({**take, "state": "transcribing", "progress": 0})
            done["words"] = self.write_words(self.folder(tid) / "mic.wav", to)
        self.save({**take, "state": "done", "progress": 0, "done_at": time.time()})
        self.tidy(take)

    def listen(self) -> None:
        """Keep the level meter alive only while somebody looks at the page."""
        want = self.settings.get("mic") if time.time() - self.looked < 4 and not self.current else ""
        if self.ear and (self.ear.name != want or not self.ear.alive()):
            self.ear.stop()
            self.ear = None
        if want and not self.ear:
            self.ear = self.make_mic(want)

    def ears(self) -> None:
        while True:
            try:
                self.listen()
            except (OSError, RuntimeError):
                pass
            time.sleep(1)

    def watch(self) -> None:
        """Notice a card, a lost microphone and the teleprompter."""
        while True:
            try:
                self.prompter.check()
                if not self.current:
                    # With the camera on the cable, get it ready before Record is pressed, so Record starts it at once.
                    # Not while Lightroom is open: it wants the camera for its own import, and takes turns badly.
                    if self.does("camera") and not self.lightroom():
                        self.camera.prepare()
                    else:
                        self.camera.look()
                mic = self.mic
                if self.current and mic and not mic.alive() and not any("microphone" in n for n in self.notes):
                    self.notes.append("The microphone stopped recording!")
                self.expire()
                if not self.current and any(t["state"] == "waiting" for t in self.list()):
                    self.work()
            except Exception as e:  # noqa: BLE001 - the watch must go on
                print("watch:", e, flush=True)
            time.sleep(4)

    def retry(self, tid: str) -> None:
        take = self.load(tid)
        self._tried.pop(tid, None)
        if take["state"] == "waiting":
            self.save({**take, "pulled": False})
            threading.Thread(target=self.work, daemon=True).start()

    # the Film page on Plutus
    def remote(self, cmd: str, value: str) -> None:
        """A button pressed on the Film page."""
        try:
            if cmd == "record":
                self.start()
            elif cmd == "stop":
                self.stop()
            elif cmd == "mic":
                self.settings.set(mic=value)
            elif cmd == "folder":
                if value not in self.videos():
                    raise RuntimeError(f"{value} is not on this Mac. Is the share connected?")
                self.settings.set(video=value)
            elif cmd == "script":
                self.prompter.show(value)
            elif cmd == "retry":
                self.retry(value)
            elif cmd == "sound_only":
                self.sound_only(value)
            elif cmd == "camera":
                self.camera.show()
            elif cmd == "forget":
                self.forget(value)
            elif cmd == "again":
                self.again(value)
            elif cmd == "step":                 # "sync=off"
                name, _, to = value.partition("=")
                if name in STEPS:
                    self.settings.set(steps={**self.settings.get("steps", {}), name: to != "off"})
        except (RuntimeError, ValueError, OSError) as e:
            self.notes.append(str(e))

    def link(self, machine: str) -> None:
        """Report to Plutus and carry out what was pressed there. About once a second while the
        Film page is open (the server holds each call that long), otherwise every ten seconds."""
        after, watched, sent = -1, False, 0
        while True:
            try:
                if watched:
                    self.looked = self.camera.watched = time.time()
                st = self.status(look=False)
                mic = self.mic or self.ear
                st.update(mics=microphones() if watched else [], level=list(mic.now[1:]) if mic else [],
                          videos=self.videos()[:60] if watched else [])
                frame = ""
                if watched and self.camera.frame and self.camera.number != sent and len(self.camera.frame) < 250_000:
                    frame, sent = base64.b64encode(self.camera.frame).decode(), self.camera.number
                if self.prompter.state in ("not set", "sign in", "off"):
                    self.plutus, watched = "off", False     # no sign-in to Plutus yet: the window asks for it
                    time.sleep(3)
                    continue
                got = self.prompter.call("/api/v1/station/sync", {"machine": machine, "status": st, "frame": frame, "after": after}, wait=30)
                after, watched, self.plutus = got["seq"], bool(got.get("watched")), "on"
                for c in got.get("commands", []):
                    self.remote(c["cmd"], c.get("value", ""))
            except Exception as e:  # noqa: BLE001 - Plutus being away must not stop the station
                self.plutus, watched = "away", False
                print("link:", e, flush=True)
                time.sleep(5)

    def status(self, look: bool = True) -> dict:
        take = self.current
        if look:
            self.looked = time.time()
        return {"recording": bool(take), "seconds": round(time.time() - take["started"]) if take else 0,
                "notes": self.notes[-3:],
                "video": self.settings.get("video"), "mic": self.settings.get("mic"),
                "camera": {"state": self.camera.state, "model": self.camera.model, "why": self.camera.why, "picture": self.camera.picture,
                           "cable": self.camera.cable, "feed": self.camera.feed},
                "share": bool(self.videos()), "plutus": self.plutus,
                "rolling": bool(take and take.get("usb")), "steps": {k: self.does(k) for k in STEPS},
                "blocked": "" if take else self.blocked(),
                "card": any(p.is_relative_to(self.volumes) for p in self.card_clips()), "prompter": {"state": self.prompter.state, "title": self.prompter.title,
                             **{k: self.prompter.screen.get(k) for k in ("playing", "percent", "part")}},
                "takes": self.list()[:12]}


# ── the page and the buttons ────────────────────────────────────────────────
def handler(st: Station, port: int):
    key = st.settings.get("key")
    page = (Path(__file__).resolve().parent / "film_station.html").read_text().replace("__KEY__", key)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def out(self, code: int, body, kind: str = "application/json") -> None:
            data = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            if getattr(self, "keyed", False):       # asked with the right key: a Stream Deck key may read the answer
                self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(data)

        def local(self) -> bool:
            # Another site pointing its own name at this computer must not get in.
            return self.headers.get("Host", "") in (f"localhost:{port}", f"127.0.0.1:{port}")

        def levels(self) -> None:
            """The meter, as fast as the microphone gives it."""
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            seen = -1
            try:
                while True:
                    mic = st.mic or st.ear
                    if not mic:
                        self.wfile.write(b"data: -120 -120\n\n")
                        time.sleep(0.2)
                        continue
                    seen, loud, peak = mic.next(seen)
                    self.wfile.write(f"data: {loud} {peak}\n\n".encode())
            except OSError:
                pass                        # the page was closed

        def do_GET(self):
            url = urlparse(self.path)
            given = (parse_qs(url.query).get("key") or [""])[0] or self.headers.get("X-Film-Key", "")
            if not self.local():
                return self.out(403, {"error": "open this on the computer itself"})
            if url.path == "/":
                return self.out(200, page, "text/html; charset=utf-8")
            if not secrets.compare_digest(given.encode(), key.encode()):
                return self.out(403, {"error": "wrong key"})
            self.keyed = True
            if url.path == "/status":
                return self.out(200, st.status())
            if url.path == "/choices":
                return self.out(200, {"videos": st.videos(), "mics": microphones()})
            if url.path == "/node":         # the rest of what this computer does for Plutus
                return self.out(200, node_state())
            if url.path == "/levels":
                return self.levels()
            if url.path == "/scripts":
                return self.out(200, st.scripts())
            if url.path == "/camera.jpg":
                after = (parse_qs(url.query).get("after") or ["0"])[0]
                number, frame = st.camera.next(int(after) if after.isdigit() else 0)
                if not frame:
                    return self.out(404, {"error": "no picture"})
                self.send_response(200)
                for k, v in (("Content-Type", "image/jpeg"), ("Content-Length", len(frame)), ("X-Number", number), ("Cache-Control", "no-store")):
                    self.send_header(k, str(v))
                self.end_headers()
                return self.wfile.write(frame)
            if url.path.startswith("/deck/"):     # Stream Deck's Website button can only GET
                return self.act(url.path[6:], {})
            self.out(404, {"error": "not here"})

        def do_POST(self):
            if not self.local() or not secrets.compare_digest(self.headers.get("X-Film-Key", "").encode(), key.encode()):
                return self.out(403, {"error": "wrong key"})
            url = urlparse(self.path)
            if url.path == "/upload":
                size = int(self.headers.get("Content-Length") or 0)
                if size > 20 << 20:
                    return self.out(413, {"error": "the file is over 20 MB"})
                return self.act("upload", {"name": (parse_qs(url.query).get("name") or ["script.txt"])[0], "data": self.rfile.read(size)})
            try:
                body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 10000)) or b"{}")
            except ValueError:
                return self.out(400, {"error": "unreadable"})
            self.act(self.path.strip("/"), body)

        def act(self, what: str, body: dict) -> None:
            try:
                if what == "toggle":
                    what = "stop" if st.current else "start"
                if what == "start":
                    st.start()
                elif what == "stop":
                    st.stop()
                elif what == "choose":
                    st.settings.set(**{k: str(body[k])[:300] for k in ("video", "mic") if k in body})
                elif what == "retry":
                    st.retry(str(body.get("id")))
                elif what == "camera":
                    st.camera.show()
                elif what == "step":
                    st.remote("step", f"{body.get('name')}={'on' if body.get('on') else 'off'}")
                elif what == "sound-only":
                    st.sound_only(str(body.get("id")))
                elif what == "forget":
                    st.forget(str(body.get("id")))
                elif what == "again":
                    st.again(str(body.get("id")))
                elif what == "script":
                    st.send_script(str(body.get("source")))
                elif what == "upload":
                    st.send_script("upload:" + st.prompter.upload(body["name"], body["data"], st.settings.get("video")))
                elif what == "sign-in":
                    st.prompter.sign_in(str(body.get("user", "")).strip(), str(body.get("password", "")))
                elif what.startswith("prompter-"):
                    st.prompter.send(what[9:])
                    st.prompter._again = 0.0
                else:
                    return self.out(404, {"error": "not here"})
                self.out(200, {"ok": True, "recording": bool(st.current)})
            except (RuntimeError, ValueError, OSError) as e:
                if not body:                # a Stream Deck button shows no answer, so the page does
                    st.notes.append(str(e))
                self.out(409, {"error": str(e)})

    return H


_NODE: dict = {"cfg": None, "at": 0.0, "state": {}}


def node_state() -> dict:
    """Whether Plutus is reached and the editor could work here, for the window."""
    cfg = _NODE["cfg"]
    if not cfg:
        return {"node": False}
    if time.time() - _NODE["at"] > 5:
        _NODE["at"], _NODE["state"] = time.time(), plutus_node.resolve_state(cfg)
    return {"node": True, "machine": cfg["machine"], "server": cfg["plutus_mcp"], "resolve": _NODE["state"]}


def node_config() -> dict | None:
    """The node's settings. Inside the app they live in Application Support, not in the app."""
    home = Path.home() / "Library/Application Support/PlutusNode/node.json"
    if not os.getenv("PLUTUS_NODE_CONFIG") and home.is_file():
        os.environ["PLUTUS_NODE_CONFIG"] = str(home)
    try:
        cfg = plutus_node.load_config()
    except (OSError, ValueError):
        return None
    return cfg if os.getenv("PLUTUS_NODE_CONFIG") or (plutus_node.HERE / "node.json").is_file() else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--videos", help="folder holding one folder per video")
    ap.add_argument("--plutus", help="HOST:PORT of the Plutus dashboard")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--links", action="store_true", help="show the Stream Deck addresses")
    ap.add_argument("--open", action="store_true", help="open the page in the browser")
    ap.add_argument("--app", action="store_true", help="started by the app: stop when its pipe closes")
    ap.add_argument("--node", action="store_true", help="also be this computer's Plutus node (machine report, jobs, the editor)")
    a = ap.parse_args()
    settings = Settings(HOME_DIR)
    settings.set(**{k: v for k, v in (("videos", a.videos), ("plutus", a.plutus)) if v})
    if a.links:
        for what in ("toggle", "start", "stop", "prompter-toggle", "prompter-back", "prompter-next", "prompter-faster", "prompter-slower"):
            print(f"{what:16} http://localhost:{a.port}/deck/{what}?key={settings.get('key')}")
        return
    TAKES.mkdir(parents=True, exist_ok=True)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", a.port), BaseHTTPRequestHandler)
    except OSError:
        if a.open:
            subprocess.run(["open", f"http://localhost:{a.port}/"])
        sys.exit("The film station is already running.")
    st = Station(settings, canon=canon_folder())
    server.RequestHandlerClass = handler(st, a.port)
    threading.Thread(target=st.watch, daemon=True).start()
    threading.Thread(target=st.ears, daemon=True).start()
    threading.Thread(target=st.camera.film, daemon=True).start()
    cfg = node_config()
    threading.Thread(target=st.link, args=((cfg or {}).get("machine") or plutus_node.DEFAULTS["machine"],), daemon=True).start()
    if cfg:
        _NODE["cfg"] = cfg
        if a.node:
            threading.Thread(target=plutus_node.run, args=(cfg,), daemon=True).start()
    print(f"Film station: http://localhost:{a.port}/   (Ctrl-C stops it)", flush=True)
    if a.open:
        subprocess.run(["open", f"http://localhost:{a.port}/"])
    if a.app:
        threading.Thread(target=lambda: (sys.stdin.read(), server.shutdown()), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    if st.current:
        st.stop()                           # closes the sound file properly; the import goes on next time
    if st.ear:
        st.ear.stop()


if __name__ == "__main__":
    main()
