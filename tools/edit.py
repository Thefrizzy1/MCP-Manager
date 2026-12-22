"""
tools/edit.py — hands-on editing over MCP.

The node on a computer with DaVinci Resolve asks here for the editor's next turn,
runs it as a session on that computer and reports the answer. The session itself
talks in the edit's chat and keeps the video's edit log.
"""
import datetime as dt
import json
import time
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field

from core import fleet, jobs, studio

_ROOT = Path(__file__).resolve().parents[1]
LOG = "edit/EDIT LOG.md"
# What an edit session may call on the plutus server. DaVinci's own tools come from the computer.
SESSION_TOOLS = ("jobs_get jobs_read_doc jobs_write_doc library_list library_read studio_view_image "
                 "jobs_video_frames edit_say edit_log studio_delegate studio_tasks").split()


def edit_prompt(task: dict, edit: dict, root: Path = _ROOT) -> str:
    """Everything a turn starts from. ``{folder}`` is filled in by the node, which knows its own paths."""
    brief = (root / "workers" / "agents" / "editor_live.md").read_text(encoding="utf-8")
    try:
        log = jobs.read_doc(task["job"], LOG, 30_000)
    except (KeyError, ValueError, FileNotFoundError):
        log = ""
    said = studio.thread(root, studio.edit_thread(task["job"]), limit=16)
    parts = [brief, "## This turn",
             f"- Video (job id for the plutus tools): `{task['job']}`",
             f"- Today is {dt.date.today().isoformat()}. You are at: {edit.get('machine', '')}.",
             "## The edit log so far\n" + (log.strip() or "Empty. This is the first session on this video."),
             "## The chat (oldest first)\n" + ("\n".join(
                 f"{'Owner' if m['role'] == 'user' else 'You' if m['role'] == 'agent' else 'System'}: {m['text']}"
                 for m in said) or "Nothing yet."),
             "## What the owner just asked\n" + (task.get("instruction") or "Start on this video.")]
    return "\n\n".join(parts)


def register_edit_tools(mcp: FastMCP, *, allow: "set[str] | None" = None):
    from core.profiles import tool_filter
    mcp = tool_filter(mcp, allow)

    class NextInput(BaseModel):
        model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
        machine: str = Field(..., description="Id of the machine asking")
        resolve_json: str = Field(default="", max_length=1000, description=(
            "JSON: installed, running, ready (the editor can reach DaVinci now), claude (a signed-in Claude is here), why"))
        busy: bool = Field(default=False, description="true = a turn is running here right now: only take note of the state, hand out nothing")

    @mcp.tool(name="edit_next", annotations={"readOnlyHint": False, "destructiveHint": False})
    async def edit_next(params: NextInput) -> str:
        """Node: say whether DaVinci Resolve is reachable here, and get the editor's next turn for this machine.

        Returns JSON. ``task`` is only handed out while DaVinci is ready; ``open`` says an edit is
        going on at this machine, ``waiting`` how many turns are queued for it.
        """
        mid = params.machine.lower()
        try:
            state = json.loads(params.resolve_json) if params.resolve_json else {}
        except ValueError:
            return "Error: resolve_json is not JSON"
        state = fleet.report_resolve(_ROOT, mid, state if isinstance(state, dict) else {})
        edit = studio.edit_open(_ROOT)
        mine = bool(edit) and edit["machine"] == mid
        out: dict = {"open": mine, "waiting": 0}
        if not mine or params.busy:
            return json.dumps(out)
        if studio.edit_cut_off(_ROOT, edit["job"], mid):
            studio.post(_ROOT, studio.edit_thread(edit["job"]), "system",
                        "Something cut my last step off (this computer restarted or lost the connection). Tell me what to do next.", "editor")
        out["waiting"] = sum(1 for t in studio.tasks(_ROOT, edit["job"], open_only=True)
                             if t["kind"] == "edit" and t["status"] == "queued")
        if not (state["ready"] and state["claude"]) or not out["waiting"]:
            return json.dumps(out)
        task = studio.next_task(_ROOT, ["editor"], mid, kinds=["edit"])
        if task:
            model = next((w["model"] for w in fleet.workers(_ROOT) if w["id"] == "editor"), "")
            out.update(task={"id": task["id"], "job": task["job"]}, prompt=edit_prompt(task, edit), resume=edit["session"],
                       edit=edit["id"], model=model, allowed=[f"mcp__plutus__{t}" for t in SESSION_TOOLS], waiting=out["waiting"] - 1)
            studio.set_activity(_ROOT, "editor", "edit", "davinci", "Editing in DaVinci")
        return json.dumps(out)

    class ReportInput(BaseModel):
        model_config = ConfigDict(extra="forbid")
        task_id: int = Field(..., description="Id of the turn")
        ok: bool = Field(..., description="true when the session ran and answered")
        text: str = Field(default="", description="The editor's answer, or what went wrong", max_length=20000)
        session: str = Field(default="", description="Session id on this machine, to continue it next turn", max_length=80)
        again: bool = Field(default=False, description="true = not the turn's fault (usage limit): keep it queued")

    @mcp.tool(name="edit_report", annotations={"readOnlyHint": False, "destructiveHint": False})
    async def edit_report(params: ReportInput) -> str:
        """Node: the editor's turn ended. Its answer (or the error) goes into the edit's chat."""
        if not any(t["id"] == params.task_id and t["kind"] == "edit" for t in studio.tasks(_ROOT, open_only=True)):
            return "Error: no open edit turn with that id"
        try:
            t = studio.finish_task(_ROOT, params.task_id, "queued" if params.again else "done" if params.ok else "failed",
                                   params.text if params.ok else "", "" if params.ok else params.text[:900])
        except (KeyError, ValueError) as e:
            return f"Error: {e}"
        edit = studio.edit_open(_ROOT)
        if params.session and edit and edit["job"] == t["job"]:
            studio.edit_session(_ROOT, edit["id"], params.session)
        if params.text:
            studio.post(_ROOT, studio.edit_thread(t["job"]), "agent" if params.ok else "system", params.text, "editor", t["id"])
        return f"✓ turn {t['id']} is {t['status']}"

    class SayInput(BaseModel):
        model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
        job: str = Field(..., description="Video folder name")
        text: str = Field(..., description="One short line for the owner: what you are on, or a question", min_length=1, max_length=1500)

    @mcp.tool(name="edit_say", annotations={"readOnlyHint": False, "destructiveHint": False})
    async def edit_say(params: SayInput) -> str:
        """Editor: say something in the edit's chat while you are still working."""
        if not jobs.job_folder(params.job):
            return f"Error: no video folder named {params.job!r}"
        studio.post(_ROOT, studio.edit_thread(params.job), "agent", params.text, "editor")
        return "✓ said"

    @mcp.tool(name="edit_log", annotations={"readOnlyHint": False, "destructiveHint": False})
    async def edit_log(params: SayInput) -> str:
        """Editor: add an entry to the video's edit log (edit/EDIT LOG.md): done, decided, still open.

        The log is what a later session on this video starts from. The date is added for you.
        """
        try:
            r = jobs.append_doc(params.job, LOG, f"\n## {time.strftime('%Y-%m-%d %H:%M')}\n{params.text.strip()}\n")
        except (KeyError, ValueError, PermissionError) as e:
            return f"Error: {e}"
        return f"✓ logged ({r['bytes']} bytes in {LOG})"
