"""core/studio.py — the production studio's working memory.

Three durable things, in one SQLite file (``data/studio.db``):

  tasks     a piece of work for one agent on one video (or the channel): research,
            script, thumbnail concepts, edit plan, shorts plan, upload pack, a chat
            message to answer. A task can wait for another task, can be found not
            required (with the reason), and survives restarts.
  messages  the chat threads: one per video plus one for the whole channel.
  runs      every time an agent worked: on what, where, how long, how it ended.
            This is each agent's timeline.

A dispatcher on a machine with a Claude login asks for the next task its agents
can do, runs the session and reports back. Nothing here starts a session itself.
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from pathlib import Path

# kind of work -> the agent that does it
KIND_AGENT = {
    "intake": "manager", "chat": "manager",
    "research": "researcher", "script": "writer",
    "thumbnail": "thumbnail", "edit_plan": "editor", "motion": "motion",
    "shorts": "shorts", "upload_pack": "publisher",
    "edit": "editor",                   # hands-on editing in DaVinci, on the machine it was dropped on
    "desk_models": "workflow_maker",    # the figure on the Models page
    "desk_film": "director",            # the figure on the Film page
    "desk_thumbs": "thumbnail",         # the thumbnail figure on the Videos page
}
MANY = ("chat", "edit", "desk_models", "desk_film", "desk_thumbs")     # kinds where every request is its own task
DESKS = {"videos": "chat", "models": "desk_models", "film": "desk_film", "thumbs": "desk_thumbs"}     # page -> the kind of task a message there is


def task_thread(kind: str, job: str) -> str:
    """Where a task's conversation is kept. The manager's is the video's own thread; a desk has one per video."""
    if kind == "edit":
        return edit_thread(job)
    return f"{kind}:{job}" if kind.startswith("desk_") else job
OPEN = ("queued", "running")
CLOSED_OK = ("done", "not_required", "approved")
STATUSES = OPEN + CLOSED_OK + ("failed", "cancelled")
CHANNEL = "channel"                     # thread / job id for talk about the whole channel
_LOCK = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT NOT NULL, kind TEXT NOT NULL, agent TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued', instruction TEXT NOT NULL DEFAULT '', result TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '', after INTEGER, machine TEXT NOT NULL DEFAULT '',
  created INTEGER NOT NULL, started INTEGER NOT NULL DEFAULT 0, finished INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS tasks_job ON tasks(job);
CREATE INDEX IF NOT EXISTS tasks_status ON tasks(status);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, thread TEXT NOT NULL, role TEXT NOT NULL, agent TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL, ts INTEGER NOT NULL, task_id INTEGER);
CREATE INDEX IF NOT EXISTS messages_thread ON messages(thread, id);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, agent TEXT NOT NULL, machine TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL DEFAULT '',
  job TEXT NOT NULL DEFAULT '', started INTEGER NOT NULL, finished INTEGER NOT NULL DEFAULT 0,
  ok INTEGER NOT NULL DEFAULT 0, text TEXT NOT NULL DEFAULT '', task_id INTEGER);
CREATE INDEX IF NOT EXISTS runs_agent ON runs(agent, id);
CREATE TABLE IF NOT EXISTS activity (
  agent TEXT PRIMARY KEY, kind TEXT NOT NULL, service TEXT NOT NULL DEFAULT '',
  label TEXT NOT NULL DEFAULT '', ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS edits (
  id INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT NOT NULL, machine TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
  session TEXT NOT NULL DEFAULT '', started INTEGER NOT NULL, ended INTEGER NOT NULL DEFAULT 0);
"""


def _connect(root: Path) -> sqlite3.Connection:
    path = Path(root) / "data" / "studio.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=20)
    con.row_factory = sqlite3.Row
    con.executescript(_SCHEMA)
    if "target" not in {r["name"] for r in con.execute("PRAGMA table_info(tasks)")}:
        con.execute("ALTER TABLE tasks ADD COLUMN target TEXT NOT NULL DEFAULT ''")
    return con


def _row(r) -> dict:
    return dict(r) if r is not None else {}


# ── tasks ────────────────────────────────────────────────────────────────────
def add_task(root: Path, job: str, kind: str, instruction: str = "", after: int | None = None,
             status: str = "queued", reason: str = "", target: str = "") -> dict:
    """Give an agent work on a video. An open task of the same kind for the same
    video is returned instead of adding a second one (chat messages excepted).
    ``target`` pins the task to one machine: only that machine's dispatcher gets it."""
    if kind not in KIND_AGENT:
        raise ValueError(f"kind must be one of {', '.join(KIND_AGENT)}")
    if status not in ("queued", "not_required"):
        raise ValueError("a new task is queued or not_required")
    now = int(time.time())
    with _LOCK, _connect(root) as con:
        if kind not in MANY:
            cur = con.execute("SELECT * FROM tasks WHERE job=? AND kind=? AND status IN ('queued','running')",
                              (job, kind)).fetchone()
            if cur:
                return _row(cur)
        c = con.execute("INSERT INTO tasks(job,kind,agent,status,instruction,reason,after,created,finished,target) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (job, kind, KIND_AGENT[kind], status, instruction[:20000], reason[:1000], after, now,
                         now if status == "not_required" else 0, target))
        return _row(con.execute("SELECT * FROM tasks WHERE id=?", (c.lastrowid,)).fetchone())


def next_task(root: Path, agents: list[str], machine: str = "", kinds: list[str] | None = None) -> dict:
    """The oldest queued task one of these agents can start now, marked running.

    A task that waits for another starts only once that one ended well (done,
    not required or approved). If the one it waits for failed, it stays queued:
    it is shown as blocked until someone retries or cancels.
    """
    if not agents:
        return {}
    now = int(time.time())
    with _LOCK, _connect(root) as con:
        marks = ",".join("?" * len(agents))
        rows = con.execute(f"SELECT * FROM tasks WHERE status='queued' AND agent IN ({marks}) ORDER BY "
                           "CASE WHEN kind='chat' OR kind LIKE 'desk_%' THEN 0 WHEN kind='intake' THEN 1 ELSE 2 END, id",
                           agents).fetchall()
        for r in rows:
            if (r["target"] and r["target"] != machine) or (kinds and r["kind"] not in kinds) \
                    or (r["kind"] == "edit" and "edit" not in (kinds or ())):
                continue        # pinned to another machine, not this dispatcher's kind, or a hands-on turn nobody asked for
            if r["after"]:
                dep = con.execute("SELECT status FROM tasks WHERE id=?", (r["after"],)).fetchone()
                if dep and dep["status"] not in CLOSED_OK:
                    continue
            con.execute("UPDATE tasks SET status='running', started=?, machine=? WHERE id=? AND status='queued'",
                        (now, machine, r["id"]))
            con.execute("INSERT INTO runs(agent,machine,kind,job,started,task_id) VALUES(?,?,?,?,?,?)",
                        (r["agent"], machine, r["kind"], r["job"], now, r["id"]))
            return _row(con.execute("SELECT * FROM tasks WHERE id=?", (r["id"],)).fetchone())
    return {}


def finish_task(root: Path, task_id: int, status: str, result: str = "", reason: str = "") -> dict:
    if status not in ("done", "failed", "not_required", "queued"):
        raise ValueError("status must be done, failed, not_required, or queued (to hand it back)")
    now = int(time.time())
    with _LOCK, _connect(root) as con:
        t = con.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not t:
            raise KeyError(f"no task {task_id}")
        back = status == "queued"                 # handed back untouched (e.g. usage limit)
        con.execute("UPDATE tasks SET status=?, result=?, reason=?, finished=?, started=? WHERE id=?",
                    (status, result[:20000], reason[:1000], 0 if back else now, 0 if back else t["started"], task_id))
        con.execute("UPDATE runs SET finished=?, ok=?, text=? WHERE task_id=? AND finished=0",
                    (now, 1 if status in ("done", "not_required") else 0,
                     ("paused: " + reason if back else (result or reason))[:400], task_id))
        con.execute("DELETE FROM activity WHERE agent=?", (t["agent"],))
        return _row(con.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())


def set_status(root: Path, task_id: int, status: str) -> dict:
    """Dashboard: retry (queued), cancel, or approve a task by hand."""
    if status not in ("queued", "cancelled", "approved"):
        raise ValueError("status must be queued, cancelled or approved")
    with _LOCK, _connect(root) as con:
        con.execute("UPDATE tasks SET status=?, finished=? WHERE id=?",
                    (status, 0 if status == "queued" else int(time.time()), task_id))
        return _row(con.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())


def tasks(root: Path, job: str = "", open_only: bool = False, limit: int = 300) -> list[dict]:
    q, args = "SELECT * FROM tasks", []
    where = []
    if job:
        where.append("job=?")
        args.append(job)
    if open_only:
        where.append("status IN ('queued','running')")
    if where:
        q += " WHERE " + " AND ".join(where)
    with _LOCK, _connect(root) as con:
        rows = [_row(r) for r in con.execute(q + " ORDER BY id DESC LIMIT ?", (*args, limit)).fetchall()]
        by_id = {r["id"]: r for r in rows}
        for r in rows:                              # a queued task whose dependency failed is blocked
            dep = by_id.get(r["after"]) if r["after"] else None
            if r["status"] == "queued" and r["after"] and dep is None:
                d = con.execute("SELECT status FROM tasks WHERE id=?", (r["after"],)).fetchone()
                dep = _row(d)
            r["blocked"] = bool(r["status"] == "queued" and dep and dep.get("status") in ("failed", "cancelled"))
            r["waiting"] = bool(r["status"] == "queued" and dep and dep.get("status") in OPEN)
    return rows


def by_job(root: Path) -> dict[str, list[dict]]:
    """Recent tasks grouped by video: what the board needs to show work and skips.

    Only the short columns: the instruction and result texts are not read.
    """
    out: dict[str, list[dict]] = {}
    with _LOCK, _connect(root) as con:
        rows = con.execute(
            "SELECT t.id, t.job, t.kind, t.agent, t.status, t.reason, t.after, d.status AS dep "
            "FROM (SELECT id, job, kind, agent, status, reason, after FROM tasks ORDER BY id DESC LIMIT 1500) t "
            "LEFT JOIN tasks d ON d.id = t.after ORDER BY t.id DESC").fetchall()
    for r in rows:
        t = dict(r)
        dep = t.pop("dep")
        queued = t["status"] == "queued"
        t["blocked"] = bool(queued and dep in ("failed", "cancelled"))
        t["waiting"] = bool(queued and dep in OPEN)
        out.setdefault(t["job"], []).append(t)
    return out


# ── chat ─────────────────────────────────────────────────────────────────────
def post(root: Path, thread: str, role: str, text: str, agent: str = "", task_id: int | None = None) -> dict:
    if role not in ("user", "agent", "system"):
        raise ValueError("role must be user, agent or system")
    with _LOCK, _connect(root) as con:
        c = con.execute("INSERT INTO messages(thread,role,agent,text,ts,task_id) VALUES(?,?,?,?,?,?)",
                        (thread, role, agent, text.strip()[:20000], int(time.time()), task_id))
        return _row(con.execute("SELECT * FROM messages WHERE id=?", (c.lastrowid,)).fetchone())


def thread(root: Path, thread_id: str, limit: int = 80) -> list[dict]:
    with _LOCK, _connect(root) as con:
        rows = con.execute("SELECT * FROM messages WHERE thread=? ORDER BY id DESC LIMIT ?", (thread_id, limit)).fetchall()
    return [_row(r) for r in reversed(rows)]


# ── hands-on edits: the Senior Editor at one machine, on one video ───────────
def edit_thread(job: str) -> str:
    """The chat of a video's edit. One per video, so coming back later continues it."""
    return f"edit:{job}"


def edit_open(root: Path) -> dict:
    """The edit going on right now, or {}. There is one editor, so at most one."""
    with _LOCK, _connect(root) as con:
        return _row(con.execute("SELECT * FROM edits WHERE status='open' ORDER BY id DESC LIMIT 1").fetchone())


def edit_start(root: Path, job: str, machine: str) -> dict:
    """Put the editor on a video at a machine. The same video again moves it to
    the new machine; another video while one is open is refused."""
    now = int(time.time())
    with _LOCK, _connect(root) as con:
        cur = con.execute("SELECT * FROM edits WHERE status='open' ORDER BY id DESC LIMIT 1").fetchone()
        if cur and cur["job"] != job:
            raise ValueError(f"the editor is still on {cur['job'][9:] or cur['job']}. Finish that one first.")
        if cur:
            if cur["machine"] != machine:           # a session lives on one machine: start a new one there
                con.execute("UPDATE edits SET machine=?, session='' WHERE id=?", (machine, cur["id"]))
                con.execute("UPDATE tasks SET target=? WHERE job=? AND kind='edit' AND status='queued'", (machine, job))
            return _row(con.execute("SELECT * FROM edits WHERE id=?", (cur["id"],)).fetchone())
        c = con.execute("INSERT INTO edits(job,machine,started) VALUES(?,?,?)", (job, machine, now))
        return _row(con.execute("SELECT * FROM edits WHERE id=?", (c.lastrowid,)).fetchone())


def edit_done(root: Path, edit_id: int) -> dict:
    """The editor leaves. What it was still asked and had not started is dropped."""
    now = int(time.time())
    with _LOCK, _connect(root) as con:
        e = con.execute("SELECT * FROM edits WHERE id=?", (edit_id,)).fetchone()
        if not e:
            raise KeyError(f"no edit {edit_id}")
        con.execute("UPDATE edits SET status='done', ended=? WHERE id=?", (now, edit_id))
        con.execute("UPDATE tasks SET status='cancelled', finished=? WHERE job=? AND kind='edit' AND status='queued'",
                    (now, e["job"]))
        return _row(con.execute("SELECT * FROM edits WHERE id=?", (edit_id,)).fetchone())


def edit_cut_off(root: Path, job: str, machine: str) -> list[int]:
    """Turns marked running on a machine that is asking for work: it is not running them (it restarted,
    or its report got lost). They end as failed, so the chat is not stuck on "working" forever."""
    now = int(time.time())
    with _LOCK, _connect(root) as con:
        ids = [r["id"] for r in con.execute(
            "SELECT id FROM tasks WHERE job=? AND kind='edit' AND status='running' AND machine=?", (job, machine))]
        for tid in ids:
            con.execute("UPDATE tasks SET status='failed', reason='cut off', finished=? WHERE id=?", (now, tid))
            con.execute("UPDATE runs SET finished=?, ok=0, text='cut off' WHERE task_id=? AND finished=0", (now, tid))
        return ids


def edit_session(root: Path, edit_id: int, session: str) -> None:
    """Remember the editor's session on its machine, so the next message continues it."""
    with _LOCK, _connect(root) as con:
        con.execute("UPDATE edits SET session=? WHERE id=?", (session[:80], edit_id))


def edits(root: Path, job: str = "", limit: int = 20) -> list[dict]:
    q, args = "SELECT * FROM edits", []
    if job:
        q, args = q + " WHERE job=?", [job]
    with _LOCK, _connect(root) as con:
        return [_row(r) for r in con.execute(q + " ORDER BY id DESC LIMIT ?", (*args, limit)).fetchall()]


# ── agent timelines ──────────────────────────────────────────────────────────
def start_run(root: Path, agent: str, machine: str = "", kind: str = "", job: str = "") -> int:
    """For work that is not a task (a scheduled round): open a run, close it with end_run."""
    with _LOCK, _connect(root) as con:
        return con.execute("INSERT INTO runs(agent,machine,kind,job,started) VALUES(?,?,?,?,?)",
                           (agent, machine, kind, job, int(time.time()))).lastrowid


def end_run(root: Path, run_id: int, ok: bool, text: str = "") -> None:
    with _LOCK, _connect(root) as con:
        con.execute("UPDATE runs SET finished=?, ok=?, text=? WHERE id=?",
                    (int(time.time()), 1 if ok else 0, text[:400], run_id))


def mark_round(root: Path, agent: str, busy: bool, text: str = "", machine: str = "") -> None:
    """A scheduled round reporting in: the first busy report opens a run, the
    report that it is done closes it. Gives rounds a place on the agent's timeline.
    An agent that is on a task already has its run: a report from it opens nothing."""
    now = int(time.time())
    with _LOCK, _connect(root) as con:
        cur = con.execute("SELECT id FROM runs WHERE agent=? AND finished=0 AND task_id IS NULL ORDER BY id DESC LIMIT 1",
                          (agent,)).fetchone()
        if busy and not cur:
            on_task = con.execute("SELECT 1 FROM runs WHERE agent=? AND finished=0 AND task_id IS NOT NULL AND started>?",
                                  (agent, now - 4 * 3600)).fetchone()
            if not on_task:
                con.execute("INSERT INTO runs(agent,machine,kind,job,started,text) VALUES(?,?,?,?,?,?)",
                            (agent, machine, "round", "", now, text[:400]))
        elif busy and cur:
            con.execute("UPDATE runs SET text=? WHERE id=?", (text[:400], cur["id"]))
        elif cur:
            con.execute("UPDATE runs SET finished=?, ok=?, text=? WHERE id=?",
                        (now, 0 if text.lower().startswith(("paused", "shift ended without")) else 1, text[:400], cur["id"]))
        if not busy:
            con.execute("DELETE FROM activity WHERE agent=?", (agent,))


def runs(root: Path, agent: str = "", limit: int = 40) -> list[dict]:
    q, args = "SELECT * FROM runs", []
    if agent:
        q += " WHERE agent=?"
        args.append(agent)
    with _LOCK, _connect(root) as con:
        return [_row(r) for r in con.execute(q + " ORDER BY id DESC LIMIT ?", (*args, limit)).fetchall()]


def agent_states(root: Path, stale_after: int = 4 * 3600) -> dict[str, dict]:
    """Per agent: what it is running now (and where), its queue, its last finished
    run, and the activity it reported itself while that is still fresh."""
    now = int(time.time())
    out: dict[str, dict] = {}
    with _LOCK, _connect(root) as con:
        for r in con.execute("SELECT * FROM runs WHERE finished=0 AND started>? ORDER BY id", (now - stale_after,)):
            out.setdefault(r["agent"], {})["now"] = _row(r)
        for r in con.execute("SELECT agent, COUNT(*) n FROM tasks WHERE status='queued' GROUP BY agent"):
            out.setdefault(r["agent"], {})["queued"] = r["n"]
        for r in con.execute("SELECT * FROM runs WHERE id IN (SELECT MAX(id) FROM runs WHERE finished>0 GROUP BY agent)"):
            out.setdefault(r["agent"], {})["last"] = _row(r)
        for r in con.execute("SELECT * FROM activity WHERE ts>?", (now - ACTIVITY_TTL,)):
            out.setdefault(r["agent"], {})["activity"] = {"kind": r["kind"], "label": r["label"], "service": r["service"]}
    return out


# ── what an agent is doing right now, for the overview ───────────────────────
ACTIVITY_KINDS = ("email", "research", "write", "edit", "thumbnail", "render", "record", "test",
                  "publish", "plan", "review", "shorts", "work")
ACTIVITY_SERVICES = ("proton", "youtube", "github", "huggingface", "comfyui", "davinci", "obs", "web")
ACTIVITY_TTL = 10 * 60                  # a reported activity is forgotten this long after its last update
ACTIVITY_LABEL = {
    "email": "Reading email", "research": "Researching", "write": "Writing", "edit": "Editing",
    "thumbnail": "Making thumbnails", "render": "Rendering", "record": "Recording the screen",
    "test": "Testing a workflow", "publish": "Preparing the upload", "plan": "Planning",
    "review": "Reviewing", "shorts": "Finding Shorts", "work": "Working",
}
# agent -> (kind, service, label) when nothing more specific is known
_AGENT_ACTIVITY = {
    "manager": ("plan", "", "Planning the work"),
    "researcher": ("research", "web", "Researching"),
    "writer": ("write", "", "Writing the script"),
    "editor": ("edit", "davinci", "Planning the cut"),
    "motion": ("edit", "", "Specifying the graphics"),
    "thumbnail": ("thumbnail", "", "Designing thumbnails"),
    "shorts": ("shorts", "youtube", "Finding Shorts moments"),
    "publisher": ("publish", "youtube", "Preparing the upload"),
    "workflow_maker": ("test", "comfyui", "Testing a workflow"),
    "director": ("review", "", "Looking at the shoot"),
    "workflow_manager": ("review", "github", "Checking the published workflows"),
}
# (agent, kind of run) -> a better answer than the agent's default
_RUN_ACTIVITY = {
    ("manager", "round"): ("email", "proton", "Reading email"),
    ("manager", "chat"): ("plan", "", "Answering in the chat"),
    ("workflow_maker", "desk_models"): ("plan", "comfyui", "Talking models with you"),
    ("director", "desk_film"): ("review", "", "Talking the shoot through"),
    ("thumbnail", "desk_thumbs"): ("thumbnail", "", "Talking thumbnails with you"),
    ("manager", "intake"): ("plan", "", "Setting up a new video"),
    ("researcher", "round"): ("research", "web", "Scanning the niche"),
}
# words in an agent's own sentence that say more: (words, kind or "" to keep it, service, label or "")
_TEXT_HINTS = (
    (("mail", "email", "inbox", "proton"), "email", "proton", "Reading email"),
    (("reddit",), "", "web", ""),
    (("screen record", "recording", "obs "), "record", "obs", "Recording the screen"),
    (("hugging face", "huggingface"), "", "huggingface", ""),
    (("pull request", "github", "repository"), "", "github", ""),
    (("transcript", "youtube", "comments", "videos in the niche"), "", "youtube", ""),
    (("comfyui", "workflow test", "testing"), "test", "comfyui", "Testing a workflow"),
    (("render",), "render", "", "Rendering"),
)


def clean_activity(kind: str, service: str = "", label: str = "") -> dict:
    """An activity in the overview's vocabulary; unknown words fall back, never fail."""
    kind = (kind or "").strip().lower().replace("-", "_")
    service = (service or "").strip().lower()
    kind = kind if kind in ACTIVITY_KINDS else "work"
    return {"kind": kind, "label": (label or "").strip()[:80] or ACTIVITY_LABEL[kind],
            "service": service if service in ACTIVITY_SERVICES else ""}


def set_activity(root: Path, agent: str, kind: str, service: str = "", label: str = "") -> dict:
    """A working agent says what it is doing right now. Kept until its task or
    round ends, or for ACTIVITY_TTL without another report."""
    a = clean_activity(kind, service, label)
    with _LOCK, _connect(root) as con:
        con.execute("INSERT OR REPLACE INTO activity(agent,kind,service,label,ts) VALUES(?,?,?,?,?)",
                    (agent, a["kind"], a["service"], a["label"], int(time.time())))
    return a


def clear_activity(root: Path, agent: str) -> None:
    with _LOCK, _connect(root) as con:
        con.execute("DELETE FROM activity WHERE agent=?", (agent,))


def derive_activity(agent: str, run_kind: str = "", text: str = "") -> dict:
    """Best guess at what a busy agent is doing, from who it is, the kind of run
    it is on and (for rounds) the sentence it last reported."""
    kind, service, label = _RUN_ACTIVITY.get((agent, run_kind)) or _AGENT_ACTIVITY.get(agent) or ("work", "", "")
    low = (text or "").lower()
    for words, k, s, lab in _TEXT_HINTS if low else ():
        if any(re.search(rf"\b{re.escape(w)}", low) for w in words):
            kind, service, label = k or kind, s, lab or (label if not k else "")
            break
    return clean_activity(kind, service, label)


def current_activity(agent: str, state: dict | None, busy: bool, text: str = "") -> dict | None:
    """The overview's ``activity`` for one agent: what it reported itself if that
    is fresh, otherwise derived; ``None`` when it is not working."""
    if not busy:
        return None
    state = state or {}
    if state.get("activity"):
        return dict(state["activity"])
    run = state.get("now") or {}
    said = (run.get("text") or text) if run.get("kind", "round") == "round" else ""
    return derive_activity(agent, run.get("kind", ""), said)


# ── what makes sense to do next on a video ───────────────────────────────────
def actions(job: dict, job_tasks: list[dict]) -> list[dict]:
    """The few things that make sense for this video right now. Work an agent
    already has in hand is not offered again; finished things are not offered."""
    st = {s["id"]: s["status"] for s in job["stages"]}
    busy = {t["kind"] for t in job_tasks if t["status"] in OPEN}
    done = lambda s: st.get(s) in ("done", "skipped")
    out: list[dict] = []

    def offer(kind: str, label: str) -> None:
        if kind not in busy:
            out.append({"id": kind, "label": label})

    if not job.get("script") and not done("script"):
        if st.get("research") == "todo":
            offer("research", "Research")
        offer("script", "Write script")
    if job.get("script") and not done("film"):
        out.append({"id": "film", "label": "Film", "route": "film"})
    if st.get("film") in ("active", "done") and not done("edit"):
        offer("edit_plan", "Start edit")
        offer("motion", "Plan graphics")
    if not job.get("thumbnails") and (job.get("script") or st.get("film") != "todo"):
        offer("thumbnail", "Draft a thumbnail")
    if done("edit") and not done("packaging") and not done("publish"):
        offer("upload_pack", "Prepare upload")
    if st.get("publish") == "done" and st.get("shorts") == "todo":
        offer("shorts", "Make Shorts")
    return out


def stage_marks(root: Path) -> dict[str, dict[str, str]]:
    """Stages that tasks settle beyond what the files show: research found not
    required is 'skipped' (shown crossed out, and it does not hold the video up)."""
    out: dict[str, dict[str, str]] = {}
    with _LOCK, _connect(root) as con:
        for r in con.execute("SELECT job, kind FROM tasks WHERE status='not_required' AND kind IN ('research','script')"):
            out.setdefault(r["job"], {})[r["kind"]] = "skipped"
    return out
