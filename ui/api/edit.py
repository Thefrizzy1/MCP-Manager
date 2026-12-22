"""Hands-on editing (the Senior Editor at one computer) and the film station, for the dashboard."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import fleet, jobs, station, studio
from ui.api.deps import verify_auth
from ui.runtime import ROOT

router = APIRouter(dependencies=[Depends(verify_auth)])


def _machine(mid: str) -> dict:
    return next((m for m in fleet.machines(ROOT) if m["id"] == mid), {})


def blocker(m: dict) -> dict | None:
    """Why the editor cannot work at this machine right now, in words for the chat. None = it can."""
    r = m.get("resolve") or {}
    name = m.get("name") or m.get("id", "that computer")
    if not m:
        return {"code": "gone", "text": "That computer is not known any more."}
    if not r.get("installed"):
        return {"code": "no_davinci", "text": f"{name} has no DaVinci Resolve, so I cannot edit there."}
    if not m.get("online") or not r.get("fresh"):
        return {"code": "off", "text": f"{name} is off or asleep. Switch it on and I start by myself."}
    if not r.get("claude"):
        return {"code": "sign_in", "text": f"Claude is not signed in on {name}. {r.get('why') or 'Sign in there once, then I start by myself.'}"}
    if not r.get("running"):
        return {"code": "closed", "text": f"DaVinci Resolve is not open on {name}. I am opening it; this takes a moment."}
    if not r.get("ready"):
        return {"code": "bridge", "text": (f"The bridge is off on {name}. In DaVinci: Workspace › Scripts › resolve_bridge. "
                                           "I start as soon as it is on.")}
    return None


def _state() -> dict:
    edit = studio.edit_open(ROOT)
    out: dict = {"edit": None, "messages": [], "busy": False, "blocker": None}
    if edit:
        m = _machine(edit["machine"])
        open_tasks = [t for t in studio.tasks(ROOT, edit["job"], open_only=True) if t["kind"] == "edit"]
        out.update(edit={**edit, "machine_name": m.get("name") or edit["machine"], "title": edit["job"][9:] or edit["job"]},
                   messages=studio.thread(ROOT, studio.edit_thread(edit["job"]), limit=60),
                   busy=any(t["status"] == "running" for t in open_tasks),
                   queued=sum(1 for t in open_tasks if t["status"] == "queued"),
                   blocker=blocker(m))
    return out


@router.get("/api/v1/edit")
async def api_edit():
    """The edit going on now: where, the chat, and what holds it up if anything does."""
    return await asyncio.to_thread(_state)


@router.get("/api/v1/edit/videos")
async def api_edit_videos():
    """The videos the editor can be pointed at, newest first, with whether it has been there before."""
    board = await asyncio.to_thread(jobs.list_jobs, ROOT)
    been = {e["job"] for e in studio.edits(ROOT, limit=200)}
    rows = [{"id": j["id"], "title": j["title"], "before": j["id"] in been,
             "filmed": any(s["id"] == "film" and s["status"] in ("active", "done") for s in j["stages"])}
            for j in board["jobs"] if not j.get("archived")]
    return {"videos": sorted(rows, key=lambda r: r["id"], reverse=True)}


class StartBody(BaseModel):
    machine: str = Field(..., max_length=60)
    job: str = Field(..., max_length=300)
    note: str = Field(default="", max_length=4000)


@router.post("/api/v1/edit/start")
async def api_edit_start(body: StartBody):
    """The editor was dropped on a computer and told which video."""
    m = _machine(body.machine.lower())
    if not (m.get("resolve") or {}).get("installed"):
        raise HTTPException(400, (blocker(m) or {}).get("text", "No DaVinci Resolve there."))
    if not await asyncio.to_thread(jobs.job_folder, body.job):
        raise HTTPException(404, "No such video")
    try:
        edit = studio.edit_start(ROOT, body.job, m["id"])
    except ValueError as e:
        raise HTTPException(409, str(e)[0].upper() + str(e)[1:])
    thread = studio.edit_thread(body.job)
    back = len(studio.edits(ROOT, body.job)) > 1
    studio.post(ROOT, thread, "system", f"Senior Editor at {m.get('name') or m['id']}" + (", back on this video." if back else "."))
    if not any(t["kind"] == "edit" for t in studio.tasks(ROOT, body.job, open_only=True)):
        studio.add_task(ROOT, body.job, "edit", body.note or (
            "You are back on this video. Read the edit log and say where things stand." if back else ""), target=m["id"])
    if body.note:
        studio.post(ROOT, thread, "user", body.note)
    return await api_edit() | {"started": edit["id"]}


class SayBody(BaseModel):
    text: str = Field(..., min_length=1, max_length=8000)


@router.post("/api/v1/edit/say")
async def api_edit_say(body: SayBody):
    edit = studio.edit_open(ROOT)
    if not edit:
        raise HTTPException(409, "The editor is not on a video. Drag it onto a computer first.")
    studio.post(ROOT, studio.edit_thread(edit["job"]), "user", body.text)
    studio.add_task(ROOT, edit["job"], "edit", body.text, target=edit["machine"])
    return await api_edit()


@router.post("/api/v1/edit/done")
async def api_edit_done():
    """The owner says the edit is finished (for now): the editor goes back to the lounge."""
    edit = studio.edit_open(ROOT)
    if not edit:
        raise HTTPException(409, "No edit is open.")
    studio.edit_done(ROOT, edit["id"])
    studio.post(ROOT, studio.edit_thread(edit["job"]), "system", "Edit closed. Point the editor at this video again to continue.")
    studio.clear_activity(ROOT, "editor")
    return await api_edit()


class FolderBody(BaseModel):
    title: str = Field(..., min_length=2, max_length=70)
    numbered: bool = False              # true = if the name is taken today, add a number


@router.post("/api/v1/film/folder")
async def api_film_folder(body: FolderBody):
    """A new video folder in the open jobs, named with today's date. Nothing else is started."""
    # "New video" can be made several times a day: the second one gets a number.
    for n in ("", *(f" {k}" for k in range(2, 10))):
        try:
            return {"job": await asyncio.to_thread(jobs.create_job, body.title + n)}
        except FileExistsError as e:
            last = e
            if not body.numbered:
                break
        except (ValueError, PermissionError) as e:
            raise HTTPException(400, str(e))
    try:
        raise last
    except FileExistsError as e:
        raise HTTPException(409, str(e))
    except (ValueError, PermissionError) as e:
        raise HTTPException(400, str(e))


# ── film station ────────────────────────────────────────────────────────────
@router.get("/api/v1/station")
async def api_station():
    """Every film station that reported lately. Asking keeps them reporting quickly."""
    return {"stations": station.ALL.view()}


class SyncBody(BaseModel):
    machine: str = Field(..., max_length=60)
    status: dict = Field(default_factory=dict)
    frame: str = Field(default="", max_length=400_000)     # what the camera sees, a small JPEG as base64
    after: int = -1                                         # last button already handled; -1 on the first call


@router.post("/api/v1/station/sync")
async def api_station_sync(body: SyncBody):
    """The film station reports and waits a moment for buttons pressed on the Film page.

    ``watched`` in the answer means somebody has the Film page open: call again at once and send the picture."""
    st = station.ALL.get(body.machine.lower())
    got = await st.sync(body.status, body.frame, body.after, station.ALL.watched())
    return got | {"watched": station.ALL.watched()}


class ButtonBody(BaseModel):
    machine: str = Field(..., max_length=60)
    cmd: str = Field(..., max_length=20)
    value: str = Field(default="", max_length=400)


@router.post("/api/v1/station/command")
async def api_station_command(body: ButtonBody):
    st = station.ALL.by_machine.get(body.machine.lower())
    if not st or not st.on():
        raise HTTPException(409, "That film station is not running. Open Plutus in the menu bar of the Mac.")
    try:
        return {"seq": st.send(body.cmd, body.value)}
    except ValueError as e:
        raise HTTPException(400, str(e))
