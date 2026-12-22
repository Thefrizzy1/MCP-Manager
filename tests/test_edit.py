"""The Senior Editor at a computer: pinned turns, one edit at a time, a chat per video, and a log
that a later session starts from. Plus the film station's link and the teleprompter's second screen."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

from core import fleet, jobs, prompter, station, studio

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "node"))


def test_a_turn_only_goes_to_the_computer_the_editor_was_dropped_on(tmp_path):
    studio.edit_start(tmp_path, "20261201_Video", "macbook")
    studio.add_task(tmp_path, "20261201_Video", "edit", "cut the intro", target="macbook")
    # The server's own dispatcher runs the editor's plans, but must never take a hands-on turn.
    assert studio.next_task(tmp_path, ["editor", "manager"], "gpu-server") == {}
    assert studio.next_task(tmp_path, ["editor"], "windows", kinds=["edit"]) == {}
    t = studio.next_task(tmp_path, ["editor"], "macbook", kinds=["edit"])
    assert t["kind"] == "edit" and t["instruction"] == "cut the intro" and t["machine"] == "macbook"


def test_every_message_is_its_own_turn_and_plans_still_are_one_per_video(tmp_path):
    a = studio.add_task(tmp_path, "v", "edit", "one", target="m")
    b = studio.add_task(tmp_path, "v", "edit", "two", target="m")
    assert a["id"] != b["id"]
    assert studio.add_task(tmp_path, "v", "edit_plan")["id"] == studio.add_task(tmp_path, "v", "edit_plan")["id"]


def test_one_edit_at_a_time_the_same_video_moves_and_done_frees_the_editor(tmp_path):
    e = studio.edit_start(tmp_path, "20261201_A", "macbook")
    studio.edit_session(tmp_path, e["id"], "abc")
    with pytest.raises(ValueError, match="still on A"):
        studio.edit_start(tmp_path, "20261202_B", "macbook")
    studio.add_task(tmp_path, "20261201_A", "edit", "wait for me", target="macbook")
    moved = studio.edit_start(tmp_path, "20261201_A", "windows")
    # A session cannot follow to another computer; the queued turn does.
    assert moved["id"] == e["id"] and moved["machine"] == "windows" and moved["session"] == ""
    assert studio.next_task(tmp_path, ["editor"], "windows", kinds=["edit"])["instruction"] == "wait for me"
    studio.add_task(tmp_path, "20261201_A", "edit", "never started", target="windows")
    studio.edit_done(tmp_path, e["id"])
    assert studio.edit_open(tmp_path) == {}
    assert not [t for t in studio.tasks(tmp_path, "20261201_A", open_only=True) if t["status"] == "queued"]
    again = studio.edit_start(tmp_path, "20261201_A", "macbook")          # coming back later
    assert again["id"] != e["id"] and len(studio.edits(tmp_path, "20261201_A")) == 2


def test_an_old_database_gets_the_new_column(tmp_path):
    import sqlite3
    (tmp_path / "data").mkdir()
    con = sqlite3.connect(tmp_path / "data" / "studio.db")
    con.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT NOT NULL, kind TEXT NOT NULL, agent TEXT NOT NULL,"
                " status TEXT NOT NULL DEFAULT 'queued', instruction TEXT NOT NULL DEFAULT '', result TEXT NOT NULL DEFAULT '',"
                " reason TEXT NOT NULL DEFAULT '', after INTEGER, machine TEXT NOT NULL DEFAULT '', created INTEGER NOT NULL,"
                " started INTEGER NOT NULL DEFAULT 0, finished INTEGER NOT NULL DEFAULT 0)")
    con.execute("INSERT INTO tasks(job,kind,agent,created) VALUES('v','research','researcher',1)")
    con.commit()
    con.close()
    assert studio.next_task(tmp_path, ["researcher"], "gpu-server")["kind"] == "research"


def _tools(tmp_path, monkeypatch):
    from mcp.server.fastmcp import FastMCP
    import tools.edit as mod
    monkeypatch.setattr(mod, "_ROOT", tmp_path)
    monkeypatch.setenv("YOUTUBE_ROOT", str(tmp_path / "yt"))
    folder = tmp_path / "yt" / "01_Open_Jobs" / "20261201_Video"
    folder.mkdir(parents=True)
    jobs._cache["ts"] = 0.0
    m = FastMCP("t")
    mod.register_edit_tools(m)

    def call(name, **args):
        res = asyncio.run(m.call_tool(name, {"params": args}))
        return (res[0] if isinstance(res, tuple) else res)[0].text
    return call, folder


def test_the_editor_only_gets_its_turn_once_davinci_answers_and_its_answer_lands_in_the_chat(tmp_path, monkeypatch):
    call, folder = _tools(tmp_path, monkeypatch)
    if not jobs.job_folder("20261201_Video"):
        pytest.skip("the video root is not taken from YOUTUBE_ROOT here")
    studio.edit_start(tmp_path, "20261201_Video", "macbook")
    studio.add_task(tmp_path, "20261201_Video", "edit", "start", target="macbook")
    off = {"installed": True, "running": True, "ready": False, "claude": True}
    got = json.loads(call("edit_next", machine="macbook", resolve_json=json.dumps(off)))
    assert got == {"open": True, "waiting": 1}                       # bridge off: it waits, nothing is taken
    got = json.loads(call("edit_next", machine="macbook", resolve_json=json.dumps(off | {"ready": True})))
    assert got["task"]["job"] == "20261201_Video" and "{folder}" in got["prompt"] and "mcp__plutus__edit_log" in got["allowed"]
    assert "first session on this video" in got["prompt"]
    assert call("edit_log", job="20261201_Video", text="Cut the intro to 12 s.").startswith("✓")
    assert "Cut the intro" in (folder / "edit" / "EDIT LOG.md").read_text()
    call("edit_report", task_id=got["task"]["id"], ok=True, text="Intro is cut.", session="s-1")
    said = studio.thread(tmp_path, studio.edit_thread("20261201_Video"))
    assert said[-1]["text"] == "Intro is cut." and said[-1]["role"] == "agent"
    assert studio.edit_open(tmp_path)["session"] == "s-1"
    # The next turn continues that session and starts from the log.
    studio.add_task(tmp_path, "20261201_Video", "edit", "now the outro", target="macbook")
    nxt = json.loads(call("edit_next", machine="macbook", resolve_json=json.dumps(off | {"ready": True})))
    assert nxt["resume"] == "s-1" and "Cut the intro to 12 s." in nxt["prompt"] and "now the outro" in nxt["prompt"]
    # Another computer asking learns nothing is open for it.
    assert json.loads(call("edit_next", machine="windows", resolve_json="{}")) == {"open": False, "waiting": 0}


def test_a_computer_says_whether_it_has_davinci_and_stale_word_is_not_ready(tmp_path, monkeypatch):
    fleet.report_resolve(tmp_path, "macbook", {"installed": True, "running": True, "ready": True, "claude": True})
    m = next(x for x in fleet.machines(tmp_path) if x["id"] == "macbook")
    assert m["resolve"]["installed"] and m["resolve"]["ready"] and m["online"]
    later = fleet.time.time() + 600
    monkeypatch.setattr(fleet.time, "time", lambda: later)
    m = next(x for x in fleet.machines(tmp_path) if x["id"] == "macbook")
    assert m["resolve"]["installed"] and not m["resolve"]["ready"]      # it still has DaVinci; it is just not answering now


def test_what_holds_the_editor_up_is_said_in_plain_words():
    from ui.api.edit import blocker
    base = {"id": "mac", "name": "MacBook", "online": True}
    r = {"installed": True, "running": True, "ready": True, "claude": True, "fresh": True, "why": ""}
    assert blocker(base | {"resolve": r}) is None
    assert blocker(base)["code"] == "no_davinci"
    assert blocker(base | {"online": False, "resolve": r})["code"] == "off"
    assert blocker(base | {"resolve": r | {"running": False, "ready": False}})["code"] == "closed"
    assert "resolve_bridge" in blocker(base | {"resolve": r | {"ready": False}})["text"]
    assert blocker(base | {"resolve": r | {"claude": False, "why": "Run /login."}})["text"].endswith("Run /login.")


def test_the_station_reports_and_gets_the_buttons_pressed_since():
    async def run():
        st = station.Station()
        first = await st.sync({"recording": False}, "", -1, True)
        assert first["commands"] == [] and st.on()
        st.send("record")
        st.send("mic", "fifine Microphone")
        got = await st.sync({"recording": False}, "", first["seq"], True)
        assert [c["cmd"] for c in got["commands"]] == ["record", "mic"] and got["commands"][1]["value"] == "fifine Microphone"
        assert (await st.sync({}, "", got["seq"], True))["commands"] == []     # nothing new: it waited a moment
        with pytest.raises(ValueError):
            st.send("format_disk")
    asyncio.run(run())


def test_scripts_in_a_folder_are_listed_likeliest_first(tmp_path, monkeypatch):
    monkeypatch.setenv("YOUTUBE_ROOT", str(tmp_path))
    folder = tmp_path / "01_Open_Jobs" / "20261201_Video"
    folder.mkdir(parents=True)
    for n in ("IDEA.md", "SCRIPT.md", "Read off v2.md", "notes.txt", "clip.mov", ".hidden.md"):
        (folder / n).write_text("x")
    jobs._cache["ts"] = 0.0
    if not jobs.job_folder("20261201_Video"):
        pytest.skip("the video root is not taken from YOUTUBE_ROOT here")
    rows = jobs.script_files("20261201_Video")
    assert [r["name"] for r in rows][:2] == ["Read off v2.md", "SCRIPT.md"] and rows[0]["likely"]
    assert {r["name"] for r in rows} == {"IDEA.md", "SCRIPT.md", "Read off v2.md", "notes.txt"}
    with pytest.raises(ValueError):
        jobs.script_path("20261201_Video", "../secret.md")


def test_dragging_the_second_screen_only_sends_the_newest_place():
    link = prompter.Link()
    for to in (0.1, 0.2, 0.3):
        link.send("seek", to=to)
    seeks = [c for c in link.queue if c["cmd"] == "seek"]
    assert len(seeks) == 1 and seeks[0]["to"] == 0.3
    assert link.send("seek", to=7) and link.queue[-1]["to"] == 1.0


def test_the_node_finds_the_bridge_and_reports_what_the_editor_needs(monkeypatch):
    import plutus_node as node
    monkeypatch.setattr(node, "resolve_app", lambda: "/Applications/DaVinci Resolve.app")
    monkeypatch.setattr(node, "resolve_running", lambda: True)
    monkeypatch.setattr(node, "bridge_on", lambda: False)
    monkeypatch.setattr(node, "scripting_on", lambda cfg: False)
    monkeypatch.setattr(node, "claude_bin", lambda cfg: "/usr/local/bin/claude")
    cfg = dict(node.DEFAULTS, resolve_mcp={"command": "python"})
    assert node.resolve_state(cfg) == {"installed": True, "running": True, "ready": False, "claude": True, "why": ""}
    monkeypatch.setattr(node, "bridge_on", lambda: True)
    assert node.resolve_state(cfg)["ready"]
    monkeypatch.setattr(node, "claude_bin", lambda cfg: "")
    assert node.resolve_state(cfg)["why"] == "Claude Code is not installed here."


def test_a_turn_that_finds_claude_signed_out_is_handed_back_and_said_once(monkeypatch, tmp_path):
    import plutus_node as node
    monkeypatch.setenv("PLUTUS_NODE_CONFIG", str(tmp_path / "node.json"))
    monkeypatch.setattr(node, "claude_bin", lambda cfg: "/x/claude")
    monkeypatch.setattr(node, "_EDIT", {"probe": (0.0, False), "opened": 0.0, "no_claude": (0.0, ""), "told": ""})

    class Done:
        stdout, stderr = json.dumps({"is_error": True, "result": "Not logged in · Please run /login"}), ""
    monkeypatch.setattr(node.subprocess, "run", lambda *a, **k: Done())
    cfg = dict(node.DEFAULTS, resolve_mcp={"command": "python"})
    turn = {"task": {"id": 1, "job": "20261201_Video"}, "prompt": "p {folder}", "allowed": []}
    first = node.run_edit_turn(cfg, turn)
    assert first["again"] and "/login" in first["text"]
    assert node.run_edit_turn(cfg, turn)["text"] == ""                  # not repeated every minute


def test_a_turn_cut_off_by_a_restart_ends_instead_of_showing_working_forever(tmp_path, monkeypatch):
    call, _ = _tools(tmp_path, monkeypatch)
    if not jobs.job_folder("20261201_Video"):
        pytest.skip("the video root is not taken from YOUTUBE_ROOT here")
    on = json.dumps({"installed": True, "running": True, "ready": True, "claude": True})
    studio.edit_start(tmp_path, "20261201_Video", "macbook")
    studio.add_task(tmp_path, "20261201_Video", "edit", "start", target="macbook")
    first = json.loads(call("edit_next", machine="macbook", resolve_json=on))
    # While the turn runs the node only says it is still there: nothing more is handed out.
    studio.add_task(tmp_path, "20261201_Video", "edit", "and then this", target="macbook")
    assert "task" not in json.loads(call("edit_next", machine="macbook", resolve_json=on, busy=True))
    # The node restarts and asks again: the old turn is closed and said so, the next one starts.
    nxt = json.loads(call("edit_next", machine="macbook", resolve_json=on))
    assert nxt["task"]["id"] != first["task"]["id"]
    assert "cut my last step off" in studio.thread(tmp_path, studio.edit_thread("20261201_Video"))[-1]["text"]
    assert call("edit_report", task_id=first["task"]["id"], ok=True, text="late").startswith("Error")


def test_each_desk_has_its_own_agent_and_its_own_thread_per_video(tmp_path):
    studio.add_task(tmp_path, "channel", "desk_models", "what is queued?")
    studio.add_task(tmp_path, "20261201_Video", "desk_film", "what is left?")
    assert studio.next_task(tmp_path, ["manager"], "gpu") == {}                 # not the manager's
    a = studio.next_task(tmp_path, ["workflow_maker", "director"], "gpu")
    b = studio.next_task(tmp_path, ["workflow_maker", "director"], "gpu")
    assert {a["agent"], b["agent"]} == {"workflow_maker", "director"}
    assert studio.task_thread("desk_film", "20261201_Video") == "desk_film:20261201_Video"
    assert studio.task_thread("chat", "20261201_Video") == "20261201_Video"      # the manager's is the video's own
    assert studio.task_thread("edit", "20261201_Video") == studio.edit_thread("20261201_Video")


def test_an_upload_is_found_by_the_length_of_the_export_when_the_names_differ():
    ups = [{"id": "aaaaaaaaaaa", "title": "MiniMax H3 Has a New Speed King on 12GB VRAM", "published": "2026-12-05", "kind": "video", "duration": 795},
           {"id": "bbbbbbbbbbb", "title": "Something Else Entirely About Cooking", "published": "2026-12-06", "kind": "video", "duration": 300}]
    job = {"id": "20261202_the newest H3 video models", "start": "2026-12-02", "title": "the newest H3 video models", "pack": ""}
    got = jobs.match_report([dict(job, lengths=[794.4, 120.0])], ups)[job["id"]]
    assert got["video"]["id"] == "aaaaaaaaaaa" and got["reason"] == "length"
    # No publish date, a date long after the folder, or a length that fits two uploads: no proof.
    assert not jobs.match_report([dict(job, lengths=[794.4])], [dict(ups[0], published="")])[job["id"]]["video"]
    assert not jobs.match_report([dict(job, lengths=[794.4])], [dict(ups[0], published="2027-03-01")])[job["id"]]["video"]
    twins = [ups[0], dict(ups[1], duration=794)]
    assert jobs.match_report([dict(job, lengths=[794.4], title="unrelated words here")], twins)[job["id"]]["reason"] != "length"


def test_export_lengths_skip_camera_files_and_takes(tmp_path):
    for name in ("G02A4046.MP4", "2026-12-15 15-53-40.mov", "Final cut.mp4", "small.mp4"):
        (tmp_path / name).write_bytes(b"0" * (jobs._BIG_VIDEO if name != "small.mp4" else 10))
    cache: dict = {}
    assert jobs.export_lengths(tmp_path, cache, probe=lambda p: 612.3) == [612.3] and len(cache) == 1
    assert jobs.export_lengths(tmp_path, cache, probe=lambda p: 1 / 0) == [612.3]       # measured once


def test_a_task_comes_with_its_full_instructions_so_any_machine_can_run_it(tmp_path, monkeypatch):
    from mcp.server.fastmcp import FastMCP
    import tools.studio as mod
    monkeypatch.setattr(mod, "_ROOT", tmp_path)
    m = FastMCP("t")
    mod.register_studio_tools(m)

    def call(**args):
        res = asyncio.run(m.call_tool("studio_next_task", {"params": args}))
        return json.loads((res[0] if isinstance(res, tuple) else res)[0].text)
    studio.post(tmp_path, studio.task_thread("desk_models", "channel"), "user", "what is queued?")
    studio.add_task(tmp_path, "channel", "desk_models", "what is queued?")
    studio.add_task(tmp_path, "20261201_Video", "research", "look into it")
    studio.edit_start(tmp_path, "20261201_Video", "macbook")
    studio.add_task(tmp_path, "20261201_Video", "edit", "cut", target="macbook")
    # A laptop takes conversations only, and never a hands-on turn even when it asks for one.
    got = call(agents_json="[]", machine="macbook", with_session=True, kinds_json='["desk_models", "chat", "edit"]')
    assert got["kind"] == "desk_models" and got["agent"] == "workflow_maker"
    s = got["session"]
    assert "# Workflow Maker" in s["prompt"] and "Owner: what is queued?" in s["prompt"]
    assert "mcp__plutus__lab_queue" in s["allowed"] and s["timeout_min"] > 0
    assert call(agents_json="[]", machine="macbook", with_session=True, kinds_json='["desk_models", "chat", "edit"]') == {}
    # A server takes everything else.
    assert call(agents_json="[]", machine="gpu-server", with_session=True)["kind"] == "research"


def test_a_node_runs_an_agent_task_and_hands_it_back_when_claude_is_signed_out(monkeypatch, tmp_path):
    import plutus_node as node
    monkeypatch.setenv("PLUTUS_NODE_CONFIG", str(tmp_path / "node.json"))
    monkeypatch.setattr(node, "claude_bin", lambda cfg: "/x/claude")
    monkeypatch.setattr(node, "_EDIT", {"probe": (0.0, False), "opened": 0.0, "no_claude": (0.0, ""), "told": ""})
    calls = []
    task = {"id": 7, "kind": "chat", "agent": "manager", "job": "channel",
            "session": {"prompt": "be the manager", "allowed": ["mcp__plutus__jobs_get"], "timeout_min": 5, "model": ""}}

    def plutus(cfg, tool, args=None, timeout=40):
        calls.append((tool, args))
        return json.dumps(task) if tool == "studio_next_task" else "ok"
    monkeypatch.setattr(node, "plutus", plutus)
    said = {"stdout": json.dumps({"is_error": False, "result": "Two videos are open."})}

    class Done:
        stderr = ""

        @property
        def stdout(self):
            return said["stdout"]
    seen = {}

    def run(cmd, **kw):
        seen.update(cmd=cmd, prompt=kw.get("input"))
        return Done()
    monkeypatch.setattr(node.subprocess, "run", run)
    cfg = dict(node.DEFAULTS, machine="macbook")
    assert node.agent_tick(cfg) == 1.0
    assert calls[-1] == ("studio_finish_task", {"task_id": 7, "status": "done", "result": "Two videos are open."})
    assert seen["prompt"] == "be the manager" and "be the manager" not in seen["cmd"]       # on stdin, not on the command line
    assert "Bash" in seen["cmd"][seen["cmd"].index("--disallowedTools") + 1]
    said["stdout"] = json.dumps({"is_error": True, "result": "Not logged in · Please run /login"})
    node.agent_tick(cfg)
    assert calls[-1][1]["status"] == "queued" and "not signed in" in calls[-1][1]["reason"]
    assert node.agent_tick(cfg) == 30.0 and calls[-1][0] == "studio_finish_task"            # it waits before asking again


def test_the_menu_helper_only_takes_shortcuts_it_understands():
    import resolve_ui as ui
    for bad in ("", "hyper+b", "cmd+notakey", 'cmd+"'):
        with pytest.raises(RuntimeError):
            ui.key(bad)
    with pytest.raises(RuntimeError, match="whole path"):
        ui.menu_click(["File"])
    names = [t["name"] for t in ui.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]]
    assert names == ["menu_list", "menu_click", "key"]


def test_a_movies_length_is_read_from_its_own_header(tmp_path):
    import struct

    def box(kind, body):
        return struct.pack(">I4s", 8 + len(body), kind) + body
    mvhd0 = box(b"mvhd", bytes(4) + bytes(8) + struct.pack(">II", 600, 600 * 754) + bytes(80))
    f = tmp_path / "a.mp4"                      # the usual order from a camera: the picture first, the index last
    f.write_bytes(box(b"ftyp", b"isom") + box(b"mdat", bytes(5000)) + box(b"moov", box(b"udta", b"x") + mvhd0))
    assert jobs.movie_seconds(f) == 754.0
    mvhd1 = box(b"mvhd", b"\x01" + bytes(3) + bytes(16) + struct.pack(">IQ", 1000, 12500) + bytes(80))
    g = tmp_path / "b.mov"
    g.write_bytes(box(b"moov", mvhd1) + box(b"mdat", bytes(10)))
    assert jobs.movie_seconds(g) == 12.5
    (tmp_path / "c.mp4").write_bytes(b"not a movie at all")
    assert jobs.movie_seconds(tmp_path / "c.mp4") == 0.0 and jobs.movie_seconds(tmp_path / "missing.mp4") == 0.0
