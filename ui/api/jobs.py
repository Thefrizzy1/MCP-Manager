"""Job board surface: the NAS video folders as jobs, their files, and manual facts."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from core import jobs, studio
from tools.jobs import sync_uploads
from ui.api.deps import verify_auth
from ui.runtime import ROOT

router = APIRouter(dependencies=[Depends(verify_auth)])

_TEXT_LIMIT = 400_000
_SYNCS: set = set()          # keeps background sync tasks referenced until done


@router.get("/api/v1/jobs")
async def api_v1_jobs(request: Request):
    """Every job, newest first. ``?refresh=1`` rescans the NAS now."""
    force = request.query_params.get("refresh") in ("1", "true")
    if force:
        await sync_uploads(ROOT, force=True)       # Rescan also re-reads the channel
    else:
        # Never make the page wait on YouTube; a stale list refreshes behind it.
        task = asyncio.create_task(sync_uploads(ROOT))
        _SYNCS.add(task)
        task.add_done_callback(_SYNCS.discard)
    # The scan is blocking filesystem work (slow on a network mount).
    data = await asyncio.to_thread(jobs.list_jobs, ROOT, force=force)
    data["activity"] = jobs.recent_activity(ROOT, limit=30)
    # What makes sense next on each video, and the work agents have in hand for it.
    by_job = await asyncio.to_thread(studio.by_job, ROOT)
    data["jobs"] = [dict(j, actions=studio.actions(j, by_job.get(j["id"], [])),
                         tasks=[{k: t[k] for k in ("id", "kind", "agent", "status", "reason")} | {
                             "blocked": t.get("blocked", False)}
                                for t in by_job.get(j["id"], []) if t["status"] in ("queued", "running", "failed")][:6])
                    for j in data["jobs"]]
    return data


@router.get("/api/v1/jobs/detail")
async def api_v1_job_detail(job: str, rel: str = ""):
    """One job plus one level of its folder (``rel`` = subfolder to open)."""
    rec = await asyncio.to_thread(jobs.get_job, ROOT, job)
    if not rec:
        raise HTTPException(404, "No such job folder")
    listing = await asyncio.to_thread(jobs.list_folder, job, rel)
    if listing is None:
        raise HTTPException(400, "Not a folder inside this job")
    return {"job": rec, "rel": rel, "files": listing, "labels": jobs.labels(ROOT),
            "activity": jobs.recent_activity(ROOT, job_id=job, limit=30)}


@router.get("/api/v1/jobs/file")
async def api_v1_job_file(job: str, rel: str):
    """Serve one file from inside a job folder: images/PDF/video inline, text as JSON."""
    path = jobs.resolve_file(job, rel)
    if not path:
        raise HTTPException(404, "No such file in this job")
    kind = jobs.file_kind(path)
    if kind == "text":
        if path.stat().st_size > _TEXT_LIMIT:
            raise HTTPException(413, "File too large to preview")
        return {"name": path.name, "text": path.read_text(encoding="utf-8", errors="replace")}
    if kind in ("image", "pdf", "video"):
        return FileResponse(str(path), headers={"Cache-Control": "private, max-age=300"})
    raise HTTPException(415, "This file type has no preview")


class JobUpdate(BaseModel):
    job: str = Field(..., min_length=1, max_length=300)
    stages: dict[str, str | None] | None = None
    archived: bool | None = None
    title: str | None = Field(default=None, min_length=1, max_length=120)      # the working title shown on the board
    archived_auto: bool = False          # true = go back to automatic archiving
    pinned: bool | None = None
    deadline: str | None = Field(default=None, max_length=10)
    note: str | None = Field(default=None, max_length=4000)
    publish_url: str | None = Field(default=None, max_length=500)
    thumbnail: str | None = Field(default=None, max_length=500)
    publish_match: bool | None = None    # false = the matched upload is the wrong video
    publish_pin: str | None = Field(default=None, max_length=200)   # video id/URL, 'none', '' = automatic
    label: str | None = Field(default=None, max_length=40)   # label id, '' = none


class LabelsBody(BaseModel):
    labels: list[dict] = Field(..., max_length=24)


@router.post("/api/v1/jobs/labels")
async def api_v1_job_labels(body: LabelsBody):
    """Replace the list of colour labels (name + colour each)."""
    try:
        return {"labels": jobs.save_labels(ROOT, body.labels)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/v1/jobs/update")
async def api_v1_job_update(body: JobUpdate):
    changes = body.model_dump(exclude_unset=True, exclude={"job", "archived_auto"})
    if body.archived_auto:
        changes["archived"] = None
    try:
        return {"ok": True, "job": jobs.update_job(ROOT, body.job, changes)}
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


class ArchiveBody(BaseModel):
    job: str = Field(..., min_length=1, max_length=300)


@router.post("/api/v1/jobs/archive_now")
async def api_v1_job_archive_now(body: ArchiveBody):
    """Archive project: move a finished video's folder out of the open jobs into the archive on the NAS."""
    from core import organiser
    try:
        dst = await asyncio.to_thread(organiser.archive, body.job)
    except (ValueError, FileExistsError, PermissionError) as e:
        raise HTTPException(400, str(e)[0].upper() + str(e)[1:])
    jobs.log_activity(ROOT, f"Archived “{body.job[9:] or body.job}” (by hand)", body.job, "you")
    return {"ok": True, "to": str(dst.relative_to(jobs.youtube_root()))}


class MatchBody(BaseModel):
    job: str = Field(..., min_length=1, max_length=300)
    # A YouTube video id or URL pins that upload to the job; "none" says no
    # upload belongs to it; "" (or "auto") goes back to automatic matching.
    video: str = Field(default="", max_length=200)


@router.post("/api/v1/jobs/match")
async def api_v1_job_match(body: MatchBody):
    """Pin the upload that belongs to a job, unlink a wrong one, or clear the pin."""
    try:
        job = await asyncio.to_thread(jobs.update_job, ROOT, body.job, {"publish_pin": body.video})
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "job": job}
