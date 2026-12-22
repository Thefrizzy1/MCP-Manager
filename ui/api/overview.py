"""Overview surface: machines, workers, and the calendar feed."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from core import calendar_feed, fleet, jobs, lab_board, node_jobs, studio
from core import trend_radar as tr
from tools.jobs import sync_uploads
from ui.api.deps import verify_auth
from ui.runtime import ROOT

router = APIRouter(dependencies=[Depends(verify_auth)])
# The feed itself: calendar apps cannot log in, so the token in the URL is the key.
public_router = APIRouter()


def _live_workers(lab: dict | None = None) -> dict[str, dict]:
    live: dict[str, dict] = {}
    hb = lab_board.heartbeat(ROOT)
    if hb.get("ts"):
        lab = lab_board.entries(ROOT) if lab is None else lab
        testing = any(m.get("status") == "testing" for m in lab.values())
        queued = sum(1 for m in lab.values() if m.get("status") == "queued")
        live["workflow_maker"] = {"text": hb.get("text", ""), "ts": hb["ts"], "busy": testing,
                                  "next": f"{queued} model(s) queued" if queued else ""}
    try:
        runs = tr.runs(ROOT, 1)
    except Exception:
        runs = []
    if runs:
        r = runs[0]
        d = r.get("detail") or {}
        found = d.get("new_signals", d.get("signals"))
        live["researcher"] = {
            "text": "Trend Radar scan" + (f": {found} new signals" if found is not None else " finished"),
            "ts": r.get("finished") or r.get("started") or 0, "busy": not r.get("finished")}
    return live


def _collect_events(lab: dict | None = None) -> list[dict]:
    """Blocking (network mount, files): call it from a worker thread."""
    board = jobs.list_jobs(ROOT)
    return calendar_feed.collect(ROOT, board["jobs"], jobs.load_uploads(ROOT)["videos"],
                                 lab_board.entries(ROOT) if lab is None else lab)


async def _events() -> list[dict]:
    await sync_uploads(ROOT)          # no-op while the stored list is fresh
    return await asyncio.to_thread(_collect_events)


# kind of node job -> (kind, service, label) of what the machine is doing meanwhile
_NODE_ACTIVITY = {
    "comfy_test": ("test", "comfyui", "Testing a workflow"),
    "render_html": ("render", "", "Rendering a thumbnail"),
    "wake": ("work", "", "Waking a machine"),
    "screen_record": ("record", "obs", "Recording the screen"),
}


def _node_activity(kind: str) -> dict:
    hit = _NODE_ACTIVITY.get(kind)
    if not hit and "record" in kind:
        hit = _NODE_ACTIVITY["screen_record"]
    if not hit and "render" in kind:
        hit = ("render", "", "Rendering")
    return studio.clean_activity(*(hit or ("work", "", kind.replace("_", " ").capitalize())))


def _machine_activities(machine_ids: list[str], running: list[dict], now: float | None = None) -> dict[str, dict]:
    """What each machine's node is doing, from the node jobs that are running.

    A node may be registered under its own name (the render node of a machine):
    such a job counts for the machine whose id starts with the same word.
    """
    import time
    now = now or time.time()
    out: dict[str, dict] = {}
    for j in running:
        if j.get("status") != "running" or now - j.get("started", 0) > node_jobs.STALE_AFTER:
            continue
        name = str(j.get("machine", ""))
        mid = name if name in machine_ids else next(
            (m for m in machine_ids if m.split("-")[0] == name.split("-")[0]), "")
        if mid:
            out[mid] = _node_activity(str(j.get("kind", "")))
    return out


def _with_activity(workers: list[dict], states: dict[str, dict]) -> list[dict]:
    for w in workers:
        w["activity"] = studio.current_activity(w["id"], states.get(w["id"]), bool(w.get("busy")), w.get("text", ""))
    return workers


def _shares(yt) -> list[dict]:
    """What the machine hosting Plutus holds: the video share with its folders counted, and every
    other folder Plutus was given, each with how full its disk is."""
    import shutil

    from config import cfg
    out: list[dict] = []

    def add(name: str, path, detail: str = "") -> None:
        try:
            du = shutil.disk_usage(path)
            out.append({"name": name, "path": str(path), "free_gb": round(du.free / 1e9), "total_gb": round(du.total / 1e9),
                        "detail": detail, "on": True})
        except OSError:
            out.append({"name": name, "path": str(path), "free_gb": 0, "total_gb": 0, "detail": "not connected", "on": False})

    if yt.is_dir():
        dirs = jobs.job_dirs(yt)
        n_open = sum(1 for _p, where in dirs.values() if where != "archive")
        add("YouTube videos", yt, f"{n_open} open, {len(dirs) - n_open} archived")
    else:
        add("YouTube videos", yt)
    for path in list(cfg.filesystem_allowed_paths or [])[:8]:
        if str(path).rstrip("/") != str(yt).rstrip("/"):
            add(str(path).rstrip("/").rsplit("/", 1)[-1] or str(path), path)
    return out


def _overview() -> dict:
    """The whole answer. Blocking (mount, files, SQLite), so it runs in a worker thread."""
    lab = lab_board.entries(ROOT)
    events = _collect_events(lab)
    states = studio.agent_states(ROOT)
    yt = jobs.youtube_root()
    machines = fleet.machines(ROOT, str(yt) if yt.is_dir() else "/")
    doing = _machine_activities([m["id"] for m in machines], node_jobs.jobs(ROOT, status="running"))
    for m in machines:
        m["activity"] = doing.get(m["id"])
        if m.get("here"):
            m["shares"] = _shares(yt)
    workers = _with_activity(fleet.workers(ROOT, _live_workers(lab), states), states)
    edit = studio.edit_open(ROOT)
    for w in workers if edit else ():
        if w["id"] == "editor":                   # at the desk for the whole edit, also between two messages
            w.update(busy=True, at=edit["machine"], since=w["since"] or edit["started"],
                     text=f"editing · {edit['job'][9:] or edit['job']}",
                     activity=w.get("activity") or studio.clean_activity("edit", "davinci", "At the edit desk"))
    return {
        "machines": machines,
        "workers": workers,
        "edit": edit or None,
        "models": list(fleet.MODELS),
        "calendar": {"path": f"/calendar/{calendar_feed.token(ROOT)}.ics", "events": len(events),
                     "upcoming": [e for e in events if e["date"] >= _today()][:12]},
    }


@router.get("/api/v1/overview")
async def api_v1_overview():
    await sync_uploads(ROOT)          # no-op while the stored list is fresh
    return await asyncio.to_thread(_overview)


def _today() -> str:
    from datetime import date
    return date.today().isoformat()


class ScheduleBody(BaseModel):
    machine: str = Field(..., max_length=60)
    enabled: bool = True
    start: str = Field(..., max_length=5)
    end: str = Field(..., max_length=5)
    days: list[int] = Field(default_factory=lambda: list(range(7)), max_length=7)
    may_wake: bool = False
    may_power_off: bool = False


@router.post("/api/v1/overview/schedule")
async def api_v1_overview_schedule(body: ScheduleBody):
    """Set the hours a machine may be switched on to work by itself."""
    try:
        fleet.set_schedule(ROOT, body.machine, body.model_dump(exclude={"machine"}))
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return await api_v1_overview()


class WorkerBody(BaseModel):
    worker: str = Field(..., max_length=40)
    model: str = Field(default="", max_length=20)
    home: str = Field(default="", max_length=60)
    schedule: str | None = Field(default=None, max_length=5)
    enabled: bool | None = None


@router.post("/api/v1/overview/worker")
async def api_v1_overview_worker(body: WorkerBody):
    """Change a worker's model or the machine it lives on."""
    try:
        fleet.set_worker(ROOT, body.worker, body.model, body.home, body.schedule, body.enabled)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return await api_v1_overview()


class MoveBody(BaseModel):
    id: str = Field(..., max_length=80)
    date: str = Field(..., max_length=10)
    note: str = Field(default="", max_length=300)


@router.post("/api/v1/calendar/move")
async def api_v1_calendar_move(body: MoveBody):
    """You moved an entry. It stays there until something newer than your change says otherwise."""
    if body.id.startswith("due-"):                 # a video deadline lives on the video
        try:
            jobs.update_job(ROOT, body.id[4:], {"deadline": body.date})
        except (KeyError, ValueError) as e:
            raise HTTPException(400, str(e))
        return await api_v1_overview()
    try:
        calendar_feed.move_event(ROOT, body.id, body.date, body.note)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return await api_v1_overview()


class TokenBody(BaseModel):
    confirm: bool = Field(default=False)


@router.post("/api/v1/calendar/new_link")
async def api_v1_calendar_new_link(body: TokenBody):
    """Replace the feed link. Everything subscribed to the old one stops updating."""
    if not body.confirm:
        raise HTTPException(400, "confirm is required")
    return {"path": f"/calendar/{calendar_feed.token(ROOT, regenerate=True)}.ics"}


@public_router.get("/calendar/{token}.ics")
async def calendar_ics(token: str):
    if not calendar_feed.check_token(ROOT, token):
        raise HTTPException(404, "Not found")
    return Response(calendar_feed.to_ics(await _events(), "YouTube channel"),
                    media_type="text/calendar; charset=utf-8",
                    headers={"Cache-Control": "private, max-age=900"})
