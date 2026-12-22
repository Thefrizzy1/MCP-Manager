"""core/agent_brief.py — who the studio's agents are for a session: which tools each may use, how long
it may take, and the full instructions a task starts from.

One place for it, on the server. A dispatcher asks the server for a task and gets the finished
instructions with it, so a brief changed here reaches every machine that runs agents (the GPU
server, a Mac, a Windows PC) without anything being updated there.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

AGENTS = Path(__file__).resolve().parents[1] / "workers" / "agents"
# Kinds that are a conversation: quick, and fine to answer from any computer with Claude on it.
TALK = ("chat", "intake", "desk_models", "desk_film", "desk_thumbs")

COMMON = ("jobs_get jobs_board jobs_read_doc jobs_write_doc library_list library_read studio_tasks studio_thread "
          "worker_report").split()
WEB = "web_search web_fetch web_read exa_search".split()
TOOLS = {
    "manager": COMMON + "studio_delegate studio_new_video jobs_update calendar_add_event calendar_events lab_list".split(),
    "researcher": COMMON + WEB + ("youtube_search youtube_video youtube_watch youtube_transcript youtube_comments "
                                  "reddit_search reddit_post_comments huggingface_model_info huggingface_search_models "
                                  "github_repo_info trend_radar_candidate trend_radar_list").split(),
    "writer": COMMON + "youtube_transcript youtube_video web_read".split(),
    "editor": COMMON + "studio_delegate studio_view_image jobs_video_frames".split(),
    "motion": COMMON + ["studio_view_image"],
    "thumbnail": COMMON + ("studio_view_image thumbnail_render jobs_video_frames youtube_search youtube_video "
                           "trend_radar_title_research library_note studio_delegate").split(),
    "shorts": COMMON + "studio_view_image youtube_transcript youtube_video youtube_comments".split(),
    "publisher": COMMON + "youtube_video youtube_keywords youtube_search trend_radar_title_research".split(),
    # The figures you talk to on a page. They answer, look things up and queue work; they do not produce.
    "workflow_maker": COMMON + WEB + ("lab_list lab_queue node_queue_job machine_report huggingface_model_info "
                                      "huggingface_search_models trend_radar_list trend_radar_candidate studio_delegate "
                                      "github_repo_info github_read_file github_search_code library_note").split(),
    "director": COMMON + "studio_view_image jobs_video_frames studio_delegate".split(),
}
TIMEOUT_MIN = {"manager": 12, "researcher": 35, "writer": 30, "editor": 25, "motion": 20,
               "thumbnail": 35, "shorts": 25, "publisher": 20, "workflow_maker": 12, "director": 10}
MODEL_FLAG = {"opus": "opus", "sonnet": "sonnet", "haiku": "haiku", "fable": ""}
# What each kind of task asks for, appended to the agent's brief.
ASK = {
    "intake": "A new video idea was just added. Set the production up as your brief describes.",
    "chat": "The owner wrote to you in this video's chat. Answer the last message as your brief describes.",
    "research": "Research this video as your brief describes.",
    "script": "Write (or revise) this video's script as your brief describes.",
    "thumbnail": "Develop thumbnail concepts for this video as your brief describes.",
    "edit_plan": "Plan the cut of this video as your brief describes.",
    "motion": "List and specify the graphics this video needs as your brief describes.",
    "shorts": "Find the short-form moments in this video as your brief describes.",
    "upload_pack": "Prepare the upload pack for this video as your brief describes.",
    # Hands-on turns in DaVinci run on the computer the editor was dropped on (node/plutus_node.py),
    # never here: they are pinned to that machine, so this dispatcher is not handed one.
    "edit": "Carry on with the cut in DaVinci Resolve as your brief describes.",
    "desk_models": "The owner is talking to you on the Models page. Answer the last message as your brief describes.",
    "desk_film": "The owner is talking to you on the Film page, about to film or filming. Answer the last message as your brief describes.",
    "desk_thumbs": ("The owner is talking to you about thumbnails (the section 'When the owner talks to you' of your brief). "
                    "Answer the last message; this is a conversation, not a concept round."),
}


# Shown on the Overview page: lets the owner see what an agent is on right now.
NOW_LINE = ("- When you switch to a different kind of work, call `worker_report` once (worker `{agent}`, a few words "
            "as `text`, `activity` = email, research, write, edit, thumbnail, render, test, publish, plan, review "
            "or shorts, and `service` = youtube, github, huggingface, comfyui, davinci or web when one is in use). "
            "It costs nothing; do not report more often than that.")


def build_prompt(task: dict) -> str:
    brief = (AGENTS / f"{task['agent']}.md").read_text()
    shared = (AGENTS / "_shared.md").read_text()
    parts = [brief, shared, NOW_LINE.format(agent=task["agent"]), "## This task", ASK[task["kind"]],
             f"- Video (job id): `{task['job']}`" if task["job"] != "channel" else "- About: the whole channel, no single video",
             f"- Task id: {task['id']} · today is {dt.date.today().isoformat()}"]
    if task.get("instruction"):
        parts.append("- What was asked:\n\n" + task["instruction"])
    if task.get("thread"):
        parts.append("## The conversation so far (oldest first)\n" + "\n".join(
            f"{m.get('agent') or ('Owner' if m['role'] == 'user' else m['role'])}: {m['text']}" for m in task["thread"]))
    return "\n\n".join(parts)


def session(task: dict, model: str = "") -> dict:
    """What a machine needs to run this task as a session, on top of the task itself."""
    agent = task["agent"]
    return {"prompt": build_prompt(task), "allowed": [f"mcp__plutus__{t}" for t in TOOLS[agent]],
            "timeout_min": TIMEOUT_MIN[agent], "model": model}
