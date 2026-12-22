#!/usr/bin/env python3
"""workers/dispatcher.py — runs the studio's agents on their tasks.

Runs on a machine with a Claude login. In a loop it asks Plutus for the next
task one of its agents can do, runs that agent as an unattended session with
only the Plutus tools the agent needs, and reports the outcome. One task at a
time. A used-up usage window hands the task back and waits for the reset.

    python3 dispatcher.py          run forever
    python3 dispatcher.py once     do at most one task, then exit

An agent = a brief (workers/agents/<agent>.md) + a tool list. No shell and no
file access on this machine: documents go through jobs_read_doc/jobs_write_doc.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("lab", HERE.parent / "lab" / "lab.py")
lab = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lab)

sys.path.insert(0, str(HERE.parent))
from core.agent_brief import ASK, MODEL_FLAG, TIMEOUT_MIN, TOOLS, build_prompt  # noqa: E402,F401  (one definition, on the server's side)


def run_one(cfg: dict, machine: str) -> str:
    """Take and run one task. Returns 'none', 'done', 'failed' or 'limit'."""
    raw = lab.plutus(cfg, "studio_next_task", {"params": {"agents_json": json.dumps(list(TOOLS)), "machine": machine}},
                     timeout=30)
    task = json.loads(raw or "{}")
    if not task:
        return "none"
    agent = task["agent"]
    lab.log(f"task {task['id']}: {task['kind']} for {agent} on {task['job']}")
    run_dir = Path(cfg["state_dir"]) / "studio" / f"{task['id']:06d}-{task['kind']}"
    run_dir.mkdir(parents=True, exist_ok=True)

    def finish(status: str, result: str = "", reason: str = "") -> None:
        try:
            lab.plutus(cfg, "studio_finish_task", {"params": {"task_id": task["id"], "status": status,
                                                              "result": result[:19000], "reason": reason[:900]}}, timeout=30)
        except Exception as e:
            lab.log(f"could not report task {task['id']}: {e}")

    try:
        settings = {w["id"]: w for w in json.loads(lab.plutus(cfg, "worker_settings", timeout=20))}
        cfg = dict(cfg, claude_model=MODEL_FLAG.get((settings.get(agent) or {}).get("model", ""), ""))
        out = run_dir / "session.log"
        lab.run_session(cfg, build_prompt(task), run_dir, out,
                        allowed=[f"mcp__plutus__{t}" for t in TOOLS[agent]],
                        timeout_min=TIMEOUT_MIN[agent], mcp=lab.write_mcp_config(cfg, run_dir))
        lab.check_usage(out)
    except lab.UsageLimit as e:
        finish("queued", reason=f"Claude usage limit reached; continues {e.resume_at:%H:%M}" if e.resume_at else "Claude usage limit reached")
        wait = max(120, (e.resume_at - dt.datetime.now()).total_seconds() + 120) if e.resume_at else 1800
        lab.log(f"usage limit; sleeping {wait / 60:.0f} min")
        time.sleep(min(wait, 6 * 3600))
        return "limit"
    except Exception as e:
        finish("failed", reason=f"the session could not run: {e}")
        return "failed"
    res = lab.session_outcome(out)
    text = str(res.get("result") or "").strip()
    if res.get("is_error") and ("authenticate" in text.lower() or "oauth" in text.lower()):
        # Not the task's fault: hand it back and wait, so it runs once someone has signed in again.
        finish("queued", reason="Claude sign-in on the server has expired; waiting for a new sign-in")
        lab.log("claude sign-in expired; sleeping 30 min")
        time.sleep(1800)
        return "limit"
    if res.get("is_error") or not text:
        finish("failed", reason=(text or "the session ended without an answer")[:800])
        return "failed"
    m = lab.re.search(r"^NOT REQUIRED:\s*(.+)$", text, lab.re.M)
    if m:
        finish("not_required", reason=m.group(1).strip())
    else:
        finish("done", result=text[-6000:])
    return "done"


def main() -> int:
    cfg = lab.load_config()
    machine = cfg.get("machine_id", "")
    once = len(sys.argv) > 1 and sys.argv[1] == "once"
    lab.log(f"dispatcher on {machine or 'this machine'} for: {', '.join(TOOLS)}")
    while True:
        try:
            state = run_one(cfg, machine)
        except Exception as e:
            state = "error"
            lab.log(f"round failed: {e}")
        if once:
            print(state)
            return 0
        if state in ("none", "error"):
            time.sleep(15)


if __name__ == "__main__":
    sys.exit(main())
