"""The film station, run end to end on made-up sound: two devices, two clocks, one finished video."""
import json
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "node"))
import film_station as fs  # noqa: E402
import film_sync as sync  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, args)], check=True)


def talk(path, seed, seconds=40):
    """Noise in irregular bursts: as unrepeating as speech."""
    ff("-f", "lavfi", "-i", f"anoisesrc=r=48000:d={seconds}:seed={seed}:c=pink",
       "-af", f"volume='0.02+0.9*pow(abs(sin(t*{1.3 + seed % 7 / 10})*sin(t*t*0.11+{seed})),3)':eval=frame", path)


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    d = tmp_path_factory.mktemp("film")
    talk(d / "room.wav", 3)
    talk(d / "other.wav", 8)
    # The mic hears the room from 2 s on; the camera from 5 s on, muffled.
    ff("-ss", 2, "-i", d / "room.wav", "-c:a", "pcm_s24le", d / "mic.wav")
    for name, src, at in (("G1.MP4", "room.wav", 5), ("G2.MP4", "other.wav", 0)):
        ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=50:d=30", "-ss", at, "-t", 30, "-i", d / src, "-map", "0:v", "-map", "1:a",
           "-af", "lowpass=f=2500,volume=0.4", "-c:v", "mpeg4", "-c:a", "aac", "-shortest", d / name)
    return d


def test_the_clip_is_placed_by_its_sound(made):
    m = sync.match(made / "G1.MP4", made / "mic.wav")
    assert m["ok"] and abs(m["offset"] - 3.0) < 0.005


def test_another_recording_is_not_taken(made):
    assert not sync.match(made / "G2.MP4", made / "mic.wav")["ok"]


def test_drift_is_found_and_one_bad_point_ignored():
    pts = [(t, 3 + 5e-5 * t) for t in range(0, 900, 100)]
    pts[4] = (400, 3.07)
    off, rate, spread, agree = sync._line(pts)
    assert abs(off - 3) < 1e-6 and abs(rate - 1.00005) < 1e-8 and agree == 8 and spread < 1e-6


@pytest.mark.parametrize("offset,rate", [(3.0, 1.0), (-4.0, 1.0), (3.0, 1.0002)])
def test_the_finished_video_is_in_sync(made, tmp_path, offset, rate):
    """Make the mic file from the clip's own sound, then compare the two tracks of the result."""
    clip, mic, out = made / "G1.MP4", tmp_path / "mic.wav", tmp_path / "out.mov"
    shift = f"adelay=delays={offset * 1000}:all=1" if offset > 0 else f"atrim=start={-offset},asetpts=PTS-STARTPTS"
    ff("-i", clip, "-vn", "-af", f"aresample=192000,asetrate={round(192000 / rate)},aresample=48000,{shift}", mic)
    sync.combine(clip, mic, {"offset": offset, "rate": rate}, out)
    info = sync.probe(out)
    assert info["kinds"].count("audio") == 2 and abs(info["duration"] - 30) < 0.1
    for k in (0, 1):
        ff("-i", out, "-map", f"0:a:{k}", tmp_path / f"{k}.wav")
    m = sync.match(tmp_path / "0.wav", tmp_path / "1.wav")
    assert m["ok"] and abs(m["offset"]) < 0.002


def station(tmp_path, monkeypatch):
    videos = tmp_path / "Videos"
    (videos / "20260101_Test").mkdir(parents=True)
    (tmp_path / "takes").mkdir()
    (tmp_path / "vol").mkdir()
    s = fs.Settings(tmp_path / "set")
    # These tests film with a card reader and start the camera by hand; the one about the camera switches it on.
    s.set(videos=str(videos), video="20260101_Test", mic="fake", steps={"camera": False})
    monkeypatch.setattr(fs.shutil, "which", lambda n, w=shutil.which: None if n == "caffeinate" else w(n))
    eos = tmp_path / "film_eos"
    eos.write_text(f"#!/bin/sh\necho $1 >> {tmp_path}/eos.log\n[ $1 = press ] && echo '{{\"state\":\"pressed\"}}' || cat {tmp_path}/eos.json\n")
    eos.chmod(0o755)
    (tmp_path / "eos.json").write_text('{"state": "blocked", "says": "No card."}')
    monkeypatch.setenv("FILM_EOS", str(eos))
    cam = fs.Camera()
    monkeypatch.setattr(cam, "plugged", lambda: None)           # whatever is on this computer's USB is not part of the test
    st = fs.Station(s, tmp_path / "takes", cam, tmp_path / "vol")
    fake = tmp_path / "film_mic"                                # talks like the real helper
    fake.write_text("#!/bin/sh\necho started\necho 'level -20.5 -12.0'\n[ -n \"$3\" ] && echo x > \"$3\"\nread stop\necho finished\n")
    fake.chmod(0o755)
    monkeypatch.setenv("FILM_MIC", str(fake))
    monkeypatch.setattr(fs, "microphones", lambda: ["fake"])    # the microphone is plugged in
    return st, videos


def test_record_then_card_gives_one_video_on_the_share(made, tmp_path, monkeypatch):
    st, videos = station(tmp_path, monkeypatch)
    dcim = tmp_path / "vol" / "CARD" / "DCIM" / "100"
    dcim.mkdir(parents=True)
    shutil.copy(made / "G2.MP4", dcim / "OLD.MP4")              # there before the take
    monkeypatch.setattr(st, "work", lambda: None)
    take = st.start()
    with pytest.raises(RuntimeError):
        st.start()
    time.sleep(0.5)
    assert st.mic.next(0) == (1, -20.5, -12.0)
    st.stop()
    monkeypatch.undo()
    shutil.copy(made / "mic.wav", st.folder(take["id"]) / "mic.wav")
    st._card = (0.0, [])
    st.work()
    assert st.load(take["id"])["state"] == "waiting"            # no new clip yet
    shutil.copy(made / "G2.MP4", dcim / "G2.MP4")
    shutil.copy(made / "G1.MP4", dcim / "G1.MP4")
    st._card = (0.0, [])
    st.work()
    got = st.load(take["id"])
    assert got["state"] == "done" and [d["clip"] for d in got["done"]] == ["G1.MP4"]
    files = [p.name for p in (videos / "20260101_Test" / "recordings").iterdir()]
    assert files == [f"{take['id']} G1.mov"]                    # one file: the microphone is its first sound track
    assert sorted(p.name for p in st.folder(take["id"]).iterdir()) == ["mic.wav", "take.json"]    # the clip copy is gone
    assert len(list(dcim.iterdir())) == 3                       # the card is untouched


def test_nothing_is_lost_when_the_share_is_away(made, tmp_path, monkeypatch):
    st, videos = station(tmp_path, monkeypatch)
    monkeypatch.setattr(st, "work", lambda: None)
    take = st.start()
    st.stop()
    monkeypatch.undo()
    shutil.copy(made / "mic.wav", st.folder(take["id"]) / "mic.wav")
    dcim = tmp_path / "vol" / "CARD" / "DCIM" / "100"
    dcim.mkdir(parents=True)
    shutil.copy(made / "G1.MP4", dcim)
    videos.rename(tmp_path / "gone")
    st._card = (0.0, [])
    st.work()
    got = st.load(take["id"])
    assert got["state"] == "waiting" and "share" in got["note"]
    (tmp_path / "gone").rename(videos)
    st.retry(take["id"])
    for _ in range(400):
        if st.load(take["id"])["state"] == "done":
            break
        time.sleep(0.1)
    assert st.load(take["id"])["state"] == "done"


def test_only_this_computer_with_the_key_gets_in(tmp_path, monkeypatch):
    st, _ = station(tmp_path, monkeypatch)
    server = ThreadingHTTPServer(("127.0.0.1", 0), None)
    port = server.server_address[1]
    server.RequestHandlerClass = fs.handler(st, port)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def code(path, **headers):
        try:
            return urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers)).status
        except urllib.error.HTTPError as e:
            return e.code
    key = st.settings.get("key")
    assert code("/") == 200 and code(f"/status?key={key}") == 200
    assert code("/deck/toggle") == 403 and code("/deck/toggle?key=x") == 403 and st.current is None
    assert code("/", Host="evil.example") == 403
    server.shutdown()


def test_a_take_cut_off_by_a_restart_is_kept(tmp_path, monkeypatch):
    st, _ = station(tmp_path, monkeypatch)
    d = st.takes / "2026-01-01 10-00-00"
    d.mkdir()
    (d / "take.json").write_text(json.dumps({"id": d.name, "video": "x", "state": "recording", "done": [], "before": []}))
    assert fs.Station(st.settings, st.takes, st.camera, st.volumes).load(d.name)["state"] == "waiting"


def test_a_voice_over_goes_to_the_share_without_a_clip(made, tmp_path, monkeypatch):
    st, videos = station(tmp_path, monkeypatch)
    monkeypatch.setattr(st, "work", lambda: None)
    take = st.start()
    st.stop()
    st.sound_only(take["id"])
    assert st.load(take["id"])["state"] == "done"
    assert (videos / "20260101_Test" / "recordings" / f"{take['id']} voice.wav").is_file()
    with pytest.raises(RuntimeError):
        st.sound_only(take["id"])


def test_the_camera_is_started_and_stopped_once(tmp_path, monkeypatch):
    st, _ = station(tmp_path, monkeypatch)
    st.settings.set(steps={"camera": True})
    monkeypatch.setattr(st, "work", lambda: None)
    with pytest.raises(RuntimeError, match="No card.*Nothing was recorded"):
        st.start()                                              # the camera cannot record: no take with sound only
    assert st.current is None and st.list() == [] and "press" not in (tmp_path / "eos.log").read_text()
    time.sleep(1.1)
    (tmp_path / "eos.json").write_text('{"state": "ready", "model": "EOS"}')
    assert st.start()["usb"]
    st.stop()
    assert (tmp_path / "eos.log").read_text().split().count("press") == 2


def test_a_clip_still_being_downloaded_is_left_alone(tmp_path, monkeypatch):
    import os
    st, _ = station(tmp_path, monkeypatch)
    st.canon = tmp_path / "canon"
    (st.canon / "2026_01_01").mkdir(parents=True)
    clip = st.canon / "2026_01_01" / "G9.MP4"
    clip.write_bytes(b"x")
    assert st._look() == []
    os.utime(clip, (time.time() - 60,) * 2)
    assert st._look() == [clip]


def test_a_script_from_the_video_folder_goes_to_the_prompter_once(tmp_path, monkeypatch):
    st, videos = station(tmp_path, monkeypatch)
    job = videos / "20260101_Test"
    (job / "IDEA.md").write_text("no")
    (job / "SCRIPT - teleprompter.txt").write_text("Hello there")
    calls = []

    def call(path, body=None, raw=None):
        calls.append((path, body, raw))
        if path == "/upload":
            st.prompter.uploads = [{"id": "abc", "name": "x"}]
            return {"id": "abc"}
        return {"screen": {"on": True}, "uploads": st.prompter.uploads}
    monkeypatch.setattr(st.prompter, "call", call)
    assert st.scripts()["files"][0] == "SCRIPT - teleprompter.txt"
    for _ in range(2):
        st.send_script("file:SCRIPT - teleprompter.txt")
    sent = [c for c in calls if c[0] == "/upload"]
    assert len(sent) == 1 and b"Hello there" in sent[0][2][0]
    assert [c[1] for c in calls if c[0] == "/command"] == [{"cmd": "load", "source": "upload:abc"}] * 2
    with pytest.raises(ValueError):
        st.send_script("file:../../secret.txt")


def test_record_is_refused_until_the_microphone_and_the_camera_are_there(tmp_path, monkeypatch):
    st, _ = station(tmp_path, monkeypatch)
    monkeypatch.setattr(fs, "microphones", lambda: [])
    assert st.blocked() == "fake is not connected."
    with pytest.raises(RuntimeError, match="not connected"):
        st.start()
    monkeypatch.setattr(fs, "microphones", lambda: ["fake"])
    st._mics = (0.0, [])
    st.settings.set(steps={"camera": True})
    st.camera.state = "closed"                                  # EOS Utility does not see a camera
    assert "camera is not connected" in st.blocked()
    st.settings.set(steps={"camera": False})                    # filming without the camera step: the mic is enough
    assert st.blocked() == ""
    st.settings.set(steps={"camera": True})
    st.camera.cable, st.camera.busy = True, True
    assert "being read off the camera" in st.blocked()          # no take while the last one's clip is fetched


def test_a_step_switched_off_is_left_out(made, tmp_path, monkeypatch):
    st, videos = station(tmp_path, monkeypatch)
    st.remote("step", "fetch=off")
    assert st.status()["steps"] == {"camera": False, "fetch": False, "sync": True, "words": True}
    monkeypatch.setattr(st, "work", lambda: None)
    take = st.start()
    st.stop()
    monkeypatch.undo()
    shutil.copy(made / "mic.wav", st.folder(take["id"]) / "mic.wav")
    st.work()                                                   # no clip is waited for: the voice is the take
    assert st.load(take["id"])["state"] == "done"
    assert [p.name for p in (videos / "20260101_Test" / "recordings").iterdir()] == [f"{take['id']} voice.wav"]


def test_a_camera_macos_holds_is_taken_for_eos_utility_then_its_live_view_is_opened(tmp_path, monkeypatch):
    st, _ = station(tmp_path, monkeypatch)
    cam, did = st.camera, []
    cam.cable = True
    states = iter([{"state": "closed"}, {"state": "no live view", "model": "EOS R6"}, {"state": "no live view", "model": "EOS R6"},
                   {"state": "opened"}, {"state": "ready", "model": "EOS R6"}, {"state": "ready", "model": "EOS R6"}])
    monkeypatch.setattr(cam, "_do", lambda what: (did.append(what), next(states))[1])
    monkeypatch.setattr(cam, "claim", lambda: did.append("claim"))
    assert cam.prepare() == "no live view"      # EOS Utility had no camera: macOS's service was made to let go
    assert cam.prepare() == "ready"             # it has the camera now: its live view was opened
    assert did == ["status", "claim", "status", "status", "open", "status"]
    assert cam.prepare() == "ready" and did[-1] == "status"     # nothing more to do


def test_a_bad_take_can_be_thrown_away(made, tmp_path, monkeypatch):
    st, _ = station(tmp_path, monkeypatch)
    monkeypatch.setattr(st, "work", lambda: None)
    take = st.start()
    with pytest.raises(RuntimeError, match="still recording"):
        st.forget(take["id"])
    st.stop()
    st.remote("forget", take["id"])
    assert not st.folder(take["id"]).exists() and st.list() == []


def test_a_finished_take_can_be_deleted_with_its_video_and_is_gone_after_a_day(made, tmp_path, monkeypatch):
    st, videos = station(tmp_path, monkeypatch)
    monkeypatch.setattr(st, "work", lambda: None)
    one, two = st.start(), None
    st.stop()
    st.sound_only(one["id"])
    out = videos / "20260101_Test" / "recordings" / f"{one['id']} voice.wav"
    assert out.is_file() and st.load(one["id"])["state"] == "done"
    time.sleep(1.1)
    two = st.start()
    st.stop()
    st.sound_only(two["id"])
    st.forget(one["id"])                                        # deleting a finished take takes its export with it
    assert not out.exists() and [t["id"] for t in st.list()] == [two["id"]]
    kept = videos / "20260101_Test" / "recordings" / f"{two['id']} voice.wav"
    st.save({**st.load(two["id"]), "done_at": time.time() - 25 * 3600})
    st.expire()                                                 # a day later it is off the list; the video stays
    assert st.list() == [] and kept.is_file()
