#!/usr/bin/env python3
"""plutus_node.py — the small program that makes a machine a Plutus node.

It only makes outgoing connections to the Plutus server. Every half minute it
reports the machine's resources, asks for its next job, does it, and reports
the result. It can do a few fixed kinds of job and nothing else:

  wake        send a wake-on-LAN packet to another machine on this network
  comfy_test  run given prompts on this machine's ComfyUI and measure time and VRAM

On a computer with DaVinci Resolve it is also where the Senior Editor works: it tells
the server whether DaVinci can be reached, and runs the editor's turns as Claude
sessions that drive DaVinci here (see "the editor" below).

When the server says the machine may power off (the server switched it on, its
work is done) and nobody has touched mouse or keyboard for a while, it shuts
the machine down. A machine a person switched on is never shut down.

    python plutus_node.py            run forever (what the service does)
    python plutus_node.py once       one report + one job, then exit (for testing)

Standard library only. Windows, Linux and macOS.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent


def state_dir() -> Path:
    """Where this node keeps its own files: next to its settings, never inside an app."""
    return Path(os.getenv("PLUTUS_NODE_CONFIG", HERE / "node.json")).parent
DEFAULTS = {
    "plutus_mcp": "http://localhost:8765/mcp",
    "machine": socket.gethostname().lower(),
    "kinds": ["comfy_test"],            # what this node does: "wake", "comfy_test"
    "report": True,                     # show this machine on the Overview page
    "comfy_dir": "",                    # ComfyUI folder (holds main.py, models/, input/)
    "comfy_python": "",                 # python that runs ComfyUI; "" = same folder's venv or python
    "comfy_args": [],
    "comfy_url": "http://127.0.0.1:8188",
    "inputs_dir": "",                   # where the standard test inputs are (e.g. a share on the NAS)
    "delete_downloads": True,           # remove models a test downloaded once it is done
    "idle_minutes": 15,                 # no input for this long before a power-off is allowed
    "poll_seconds": 30,
    "disk_path": "",
    "name": "",                         # display name on the Overview
    "role": "",                         # one sentence: what this machine is for
    "can": [],                          # what it can do, as short lines
    "form": "",                         # how it is drawn: "server" or "laptop"
    "edit": "auto",                     # host the Senior Editor: "auto" = when DaVinci Resolve is installed
    "claude_bin": "",                   # the Claude CLI; "" = look for it
    "resolve_mcp": {},                  # the DaVinci MCP server: {"command", "args", "env"}; {} = from ~/.claude.json
    "videos_dir": "",                   # where the open video folders are on this computer (the mounted share)
    "edit_minutes": 60,                 # longest one turn of the editor may take
    "agents": "auto",                   # run the studio's agents here: "auto" = when a Claude CLI is found
    "agent_kinds": [],                  # which kinds of task; [] = conversations on a Mac or PC, everything on Linux
}
WIN = platform.system() == "Windows"
MAC = platform.system() == "Darwin"


def _sysctl(key: str) -> str:
    try:
        return subprocess.run(["sysctl", "-n", key], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    path = Path(os.getenv("PLUTUS_NODE_CONFIG", HERE / "node.json"))
    if path.is_file():
        cfg.update(json.loads(path.read_text(encoding="utf-8")))
    return cfg


def log(msg: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


# ── talking to Plutus (MCP over HTTP) ────────────────────────────────────────
_SESSIONS: dict = {}              # (server, thread) -> session id, so frequent callers do not greet every time


def plutus(cfg: dict, tool: str, args: dict | None = None, timeout: int = 40) -> str:
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if os.getenv("PLUTUS_MCP_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["PLUTUS_MCP_TOKEN"]

    def post(body: dict, sid: str = ""):
        h = dict(headers, **({"Mcp-Session-Id": sid} if sid else {}))
        req = urllib.request.Request(cfg["plutus_mcp"], json.dumps(body).encode(), h)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text = r.read().decode()
            m = re.search(r"\{.*\}", text, re.S)
            return r.headers.get("Mcp-Session-Id", sid), (json.loads(m.group(0)) if m else {})

    def call(sid: str):
        return post({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                     "params": {"name": tool, "arguments": {"params": args or {}}}}, sid)[1]

    key = (cfg["plutus_mcp"], threading.get_ident())
    res = None
    if _SESSIONS.get(key):
        try:
            res = call(_SESSIONS[key])
        except urllib.error.HTTPError:          # the server restarted and forgot the session
            _SESSIONS.pop(key, None)
    if res is None:
        sid, _ = post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "plutus-node", "version": "1"}}})
        post({"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
        _SESSIONS[key] = sid
        res = call(sid)
    if "error" in res:
        raise RuntimeError(f"{tool}: {res['error']}")
    text = "\n".join(c.get("text", "") for c in res.get("result", {}).get("content", []))
    # A tool that refused its input answers normally but flags the result as an
    # error. Treat that as a failure too, or a rejected report looks like a sent one.
    if res.get("result", {}).get("isError"):
        raise RuntimeError(f"{tool}: {text[:300]}")
    return text


# ── this machine ─────────────────────────────────────────────────────────────
def gpu_now() -> dict:
    if MAC:                                         # Apple silicon: the chip is the GPU, memory is shared
        chip = _sysctl("machdep.cpu.brand_string")
        return {"gpu": chip} if chip else {}
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used,utilization.gpu",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=15).stdout
        name, total, used, util = [x.strip() for x in out.strip().splitlines()[0].split(",")]
        return {"gpu": name.replace("NVIDIA ", "").replace("GeForce ", ""), "vram_gb": round(int(total) / 1024),
                "vram_used_gb": round(int(used) / 1024, 1), "gpu_util": int(util)}
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return {}


def ram_gb() -> int:
    try:
        if WIN:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = MS()
            ms.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            return round(ms.ullTotalPhys / 1e9)
        if MAC:
            return round(int(_sysctl("hw.memsize")) / 1024 ** 3)
        with open("/proc/meminfo") as fh:
            return round(int(next(l for l in fh if l.startswith("MemTotal:")).split()[1]) / 1e6)
    except Exception:
        return 0


_STATIC: dict = {}                # values that do not change while this program runs


def boot_ts() -> int:
    """When the machine started. Read once: it cannot change without a restart of this program."""
    if not _STATIC.get("boot_ts"):
        _STATIC["boot_ts"] = _boot_ts()
    return _STATIC["boot_ts"]


def _boot_ts() -> int:
    try:
        if WIN:
            import ctypes
            return int(time.time() - ctypes.windll.kernel32.GetTickCount64() / 1000)
        if MAC:
            return int(re.search(r"sec = (\d+)", _sysctl("kern.boottime")).group(1))
        with open("/proc/uptime") as fh:
            return int(time.time() - float(fh.read().split()[0]))
    except Exception:
        return 0


def idle_seconds() -> float:
    """Seconds since the last mouse or keyboard input. Unknown counts as 'just now'."""
    if not WIN:
        return 1e9                                  # servers: nobody sits at them
    try:
        import ctypes

        class LII(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
        lii = LII()
        lii.cbSize = ctypes.sizeof(LII)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0.0
        return (ctypes.windll.kernel32.GetTickCount() - lii.dwTime) / 1000.0
    except Exception:
        return 0.0


def lan_mac(cfg: dict) -> str:
    """MAC of the network adapter this machine uses to reach the server.

    That is the adapter a wake packet has to hit. A machine with several
    adapters (VPN, virtual switches) must not report one of the others.
    Looked up again once an hour; a guess (network not up yet) is never kept.
    """
    hit = _STATIC.get("mac")
    if hit and time.time() - hit[1] < 3600:
        return hit[0]
    mac = _adapter_mac(cfg)
    if mac:
        _STATIC["mac"] = (mac, time.time())
        return mac
    return ":".join(f"{(uuid.getnode() >> sh) & 0xff:02X}" for sh in range(40, -1, -8))


def _adapter_mac(cfg: dict) -> str:
    """The adapter's MAC, or '' when it could not be found."""
    try:
        host = re.sub(r"^https?://", "", cfg["plutus_mcp"]).split("/")[0].split(":")[0]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((host, 9))
            ip = sock.getsockname()[0]
        if MAC:
            out = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=10).stdout
            for block in re.split(r"\n(?=\S)", out):
                if f"inet {ip} " in block:
                    m = re.search(r"ether ([0-9a-f:]{17})", block)
                    if m:
                        return m.group(1).upper()
        if WIN:
            out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                  f"(Get-NetIPAddress -IPAddress {ip} | Get-NetAdapter).MacAddress"],
                                 capture_output=True, text=True, timeout=20).stdout.strip()
            if re.fullmatch(r"([0-9A-Fa-f]{2}-){5}[0-9A-Fa-f]{2}", out):
                return out.replace("-", ":").upper()
        else:
            out = subprocess.run(["ip", "-o", "-4", "addr", "show"], capture_output=True, text=True, timeout=10).stdout
            dev = next((l.split()[1] for l in out.splitlines() if f" {ip}/" in l), "")
            if dev:
                return Path(f"/sys/class/net/{dev}/address").read_text().strip().upper()
    except Exception:
        pass
    return ""


def readiness(cfg: dict) -> list[dict]:
    """What this machine can do for Plutus right now, as a short checklist for the Overview.
    Only what is set up here is listed: a machine without ComfyUI simply has no ComfyUI line."""
    out: list[dict] = []

    def add(rid: str, label: str, state: str, note: str = "") -> None:
        out.append({"id": rid, "label": label, "state": state, "note": note})

    if cfg.get("comfy_dir"):
        there = (Path(cfg["comfy_dir"]) / "main.py").is_file()
        add("comfy", "ComfyUI", "ready" if there and comfy_up(cfg) else "off" if there else "missing",
            "" if there and comfy_up(cfg) else "Starts by itself when a test comes in." if there else "comfy_dir does not hold ComfyUI.")
    if resolve_app():
        st = resolve_state(cfg)
        add("davinci", "DaVinci", "ready" if st["ready"] else "off",
            "" if st["ready"] else "Open, but the bridge is off." if st["running"] else "Closed. It is opened when an edit starts.")
        share = bool(cfg.get("videos_dir") and Path(cfg["videos_dir"]).is_dir()) or bool(MAC and job_folder_here(cfg, "") )
        missing = [w for w, ok in (("DaVinci reachable", st["ready"]), ("Claude signed in", st["claude"]), ("the video share", share)) if not ok]
        add("editing", "Editing", "ready" if not missing else "off", "" if not missing else "Needs: " + ", ".join(missing) + ".")
    if cfg.get("videos_dir") or MAC:
        on = bool(job_folder_here(cfg, ""))
        add("share", "Video share", "ready" if on else "off", "" if on else "The share with the videos is not connected.")
    if "render_html" in cfg.get("kinds", []):
        add("render", "Thumbnails", "ready")
    return out


def specs(cfg: dict) -> dict:
    if "fixed" not in _STATIC:
        _STATIC["fixed"] = {"cores": os.cpu_count() or 0, "ram_gb": ram_gb(),
                            "os": f"{platform.system()} {platform.release()}"}
    out = dict(_STATIC["fixed"], boot_ts=boot_ts(), mac=lan_mac(cfg))
    try:
        du = shutil.disk_usage(cfg["disk_path"] or cfg["comfy_dir"] or str(HERE))
        out.update(disk_free_gb=round(du.free / 1e9), disk_total_gb=round(du.total / 1e9))
    except OSError:
        pass
    out.update(gpu_now())
    try:
        out["ready"] = readiness(cfg)
    except Exception:                               # noqa: BLE001 - a checklist must never stop the report
        pass
    return out


# ── job: wake ────────────────────────────────────────────────────────────────
def magic_packet(mac: str) -> bytes:
    raw = bytes.fromhex(re.sub(r"[^0-9A-Fa-f]", "", mac))
    if len(raw) != 6:
        raise ValueError("MAC address must have 6 bytes")
    return b"\xff" * 6 + raw * 16


def do_wake(cfg: dict, payload: dict) -> dict:
    packet = magic_packet(payload["mac"])
    targets = [payload.get("broadcast") or "255.255.255.255"]
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        for _ in range(3):
            for t in targets:
                for port in (9, 7):
                    s.sendto(packet, (t, port))
            time.sleep(0.4)
    finally:
        s.close()
    return {"sent": True, "target": payload.get("target", "")}


# ── job: comfy_test ──────────────────────────────────────────────────────────
def comfy_get(cfg: dict, path: str, timeout: int = 10):
    with urllib.request.urlopen(cfg["comfy_url"].rstrip("/") + path, timeout=timeout) as r:
        return json.loads(r.read().decode())


def comfy_up(cfg: dict) -> bool:
    try:
        comfy_get(cfg, "/system_stats", 4)
        return True
    except Exception:
        return False


def start_comfy(cfg: dict):
    """Start ComfyUI if it is not answering. Returns the process we started, or None."""
    if comfy_up(cfg):
        return None
    cdir = Path(cfg["comfy_dir"])
    if not (cdir / "main.py").is_file():
        raise RuntimeError(f"ComfyUI not found: set comfy_dir (looked in {cdir or 'nothing set'})")
    py = cfg["comfy_python"]
    if not py:
        for cand in (cdir / "venv" / ("Scripts/python.exe" if WIN else "bin/python"),
                     cdir.parent / "python_embeded" / "python.exe", cdir / ".venv" / ("Scripts/python.exe" if WIN else "bin/python")):
            if cand.is_file():
                py = str(cand)
                break
    port = cfg["comfy_url"].rsplit(":", 1)[-1].strip("/")
    logf = open(HERE / "comfyui.log", "w")
    proc = subprocess.Popen([py or sys.executable, "main.py", "--port", port, *cfg["comfy_args"]],
                            cwd=str(cdir), stdout=logf, stderr=subprocess.STDOUT)
    for _ in range(150):
        if proc.poll() is not None:
            raise RuntimeError("ComfyUI stopped while starting; see comfyui.log next to the node")
        if comfy_up(cfg):
            return proc
        time.sleep(2)
    proc.terminate()
    raise RuntimeError("ComfyUI did not answer within 5 minutes")


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "plutus-node"})
    if os.getenv("HF_TOKEN") and "huggingface.co" in url:
        req.add_header("Authorization", "Bearer " + os.environ["HF_TOKEN"])
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as fh:
        shutil.copyfileobj(r, fh, 4 * 1024 * 1024)
    tmp.replace(dest)


def find_model(models: Path, dest: str, name: str) -> Path | None:
    base = models / dest
    if (base / name).is_file():
        return base / name
    hit = next(base.rglob(name), None) if base.is_dir() else None
    return hit


def use_paths(prompt: dict, renames: dict[str, str]) -> dict:
    """The prompt with every loader input that names a file found in a subfolder
    pointed at that subfolder path."""
    out = {}
    for node_id, node in prompt.items():
        node = dict(node)
        node["inputs"] = {k: (renames.get(v, v) if isinstance(v, str) else v)
                          for k, v in (node.get("inputs") or {}).items()}
        out[node_id] = node
    return out


def do_comfy_test(cfg: dict, payload: dict) -> dict:
    cdir = Path(cfg["comfy_dir"])
    fetched: list[Path] = []
    started = None
    result: dict = {"runs": [], "gpu": gpu_now().get("gpu", "")}
    renames: dict[str, str] = {}
    try:
        for m in payload.get("models") or []:
            found = find_model(cdir / "models", m["dest"], m["name"]) if m.get("name") else None
            if found:
                # Already here, maybe in a subfolder. ComfyUI then lists it as
                # "Sub\\name", so the prompt has to ask for it that way.
                rel = found.relative_to(cdir / "models" / m["dest"])
                if len(rel.parts) > 1:
                    renames[m["name"]] = ("\\" if WIN else "/").join(rel.parts)
                continue
            if not m.get("required", True):
                continue
            target = cdir / "models" / m["dest"] / m["name"]
            log(f"downloading {m['name']}")
            download(m["url"], target)
            fetched.append(target)
        for name in payload.get("inputs") or []:
            src = Path(cfg["inputs_dir"]) / name
            if not src.is_file():
                raise RuntimeError(f"standard input missing: {name} (looked in {cfg['inputs_dir'] or 'inputs_dir not set'})")
            if not (cdir / "input" / name).is_file():
                shutil.copy2(src, cdir / "input" / name)
        started = start_comfy(cfg)
        if renames:
            payload = dict(payload, prompts=[dict(p, prompt=use_paths(p["prompt"], renames))
                                             for p in payload.get("prompts") or []])
            result["renamed"] = renames
        for p in payload.get("prompts") or []:
            run = {"name": p.get("name", "run"), "ok": False}
            t0 = time.time()
            peak = 0.0
            try:
                req = urllib.request.Request(cfg["comfy_url"].rstrip("/") + "/prompt",
                                             json.dumps({"prompt": p["prompt"], "client_id": "plutus-node"}).encode(),
                                             {"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    pid = json.loads(r.read().decode())["prompt_id"]
                limit = t0 + float(payload.get("timeout_min", 45)) * 60
                while True:
                    peak = max(peak, gpu_now().get("vram_used_gb", 0.0))
                    hist = comfy_get(cfg, f"/history/{pid}").get(pid)
                    if hist:
                        status = hist.get("status") or {}
                        run["ok"] = status.get("status_str") == "success" or (status.get("completed") is True)
                        if not run["ok"]:
                            msgs = [m for m in status.get("messages") or [] if m and m[0] == "execution_error"]
                            run["error"] = str((msgs[0][1] if msgs else status).get("exception_message", status))[:400] \
                                if msgs else str(status)[:400]
                        break
                    if time.time() > limit:
                        run["error"] = "timed out"
                        break
                    time.sleep(2)
            except Exception as e:
                run["error"] = str(e)[:400]
            run.update(seconds=round(time.time() - t0, 1), peak_vram_gb=round(peak, 1))
            result["runs"].append(run)
            log(f"{run['name']}: {'ok' if run['ok'] else 'FAILED'} in {run['seconds']} s, peak {run['peak_vram_gb']} GB")
    finally:
        if started:
            started.terminate()
            try:
                started.wait(timeout=60)
            except subprocess.TimeoutExpired:
                started.kill()
        if cfg["delete_downloads"]:
            for f in fetched:
                try:
                    f.unlink()
                except OSError:
                    pass
            result["deleted_downloads"] = len(fetched)
    result["ok"] = bool(result["runs"]) and all(r["ok"] for r in result["runs"])
    return result


# ── job: render_html ─────────────────────────────────────────────────────────
def do_render_html(cfg: dict, payload: dict, job_id: int = 0) -> dict:
    """Render an HTML page (a thumbnail) to PNG with a headless browser and hand it back.

    Needs the playwright package and its Chromium on this machine."""
    import base64
    from playwright.sync_api import sync_playwright
    html = plutus(cfg, "node_fetch_render", {"job_id": job_id}, timeout=120)
    if html.startswith("Error:"):
        raise RuntimeError(html)
    w, h = int(payload.get("width", 1280)), int(payload.get("height", 720))
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": w, "height": h})
        page.set_content(html, wait_until="networkidle", timeout=60000)
        page.evaluate("document.fonts ? document.fonts.ready.then(() => true) : true")
        page.wait_for_timeout(400)
        png = page.screenshot(type="png", clip={"x": 0, "y": 0, "width": w, "height": h})
        browser.close()
    answer = plutus(cfg, "node_put_render", {"job_id": job_id, "data_b64": base64.b64encode(png).decode()}, timeout=120)
    if not answer.startswith("✓"):
        raise RuntimeError(answer)
    return {"ok": True, "saved": payload.get("out", ""), "bytes": len(png)}


# ── the editor: Claude sessions that drive DaVinci Resolve on this computer ──
RESOLVE_APPS = (["/Applications/DaVinci Resolve/DaVinci Resolve.app", "/Applications/DaVinci Resolve.app"] if MAC else
                [r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Resolve.exe"] if WIN else ["/opt/resolve/bin/resolve"])
MODEL_FLAG = {"opus": "opus", "sonnet": "sonnet", "haiku": "haiku"}
_EDIT: dict = {"probe": (0.0, False), "opened": 0.0, "no_claude": (0.0, ""), "told": ""}


def resolve_app() -> str:
    return next((p for p in RESOLVE_APPS if os.path.exists(p)), "")


def resolve_running() -> bool:
    try:
        if WIN:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Resolve.exe", "/NH"], capture_output=True, text=True, timeout=15).stdout
            return "Resolve.exe" in out
        pat = "DaVinci Resolve.app/Contents/MacOS/Resolve" if MAC else "/opt/resolve/bin/resolve"
        return subprocess.run(["pgrep", "-f", pat], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def resolve_mcp(cfg: dict) -> dict:
    """How to start the DaVinci MCP server here: from node.json, else as Claude Code has it."""
    if cfg.get("resolve_mcp"):
        return cfg["resolve_mcp"]
    try:
        servers = json.loads((Path.home() / ".claude.json").read_text(encoding="utf-8")).get("mcpServers") or {}
    except (OSError, ValueError):
        return {}
    hit = next((v for k, v in servers.items() if "resolve" in k.lower() and v.get("command")), {})
    return {k: hit[k] for k in ("command", "args", "env") if k in hit}


def bridge_on() -> bool:
    """The in-app bridge (Workspace > Scripts > resolve_bridge) listens on a local port while it runs."""
    port = 49632
    try:
        path = os.getenv("DAVINCI_RESOLVE_BRIDGE_CONFIG") or Path.home() / ".config/davinci-resolve-mcp/bridge.json"
        port = int(json.loads(Path(path).read_text(encoding="utf-8")).get("port", port))
    except (OSError, ValueError, TypeError):
        pass
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1.5):
            return True
    except OSError:
        return False


def scripting_on(cfg: dict) -> bool:
    """DaVinci Resolve Studio answers scripts from outside directly. Asked at most every 20 seconds."""
    when, last = _EDIT["probe"]
    if time.time() - when < 20:
        return last
    mcp, ok = resolve_mcp(cfg), False
    env = mcp.get("env") or {}
    if mcp.get("command") and env.get("RESOLVE_SCRIPT_API"):
        code = ("import sys,os;sys.path.insert(0,os.path.join(os.environ['RESOLVE_SCRIPT_API'],'Modules'));"
                "import DaVinciResolveScript as d;print('ok' if d.scriptapp('Resolve') else 'no')")
        try:
            out = subprocess.run([mcp["command"], "-c", code], capture_output=True, text=True, timeout=12,
                                 env={**os.environ, **env}).stdout
            ok = out.strip() == "ok"
        except (OSError, subprocess.TimeoutExpired):
            ok = False
    _EDIT["probe"] = (time.time(), ok)
    return ok


def claude_bin(cfg: dict) -> str:
    if cfg.get("claude_bin"):
        return cfg["claude_bin"] if os.path.exists(cfg["claude_bin"]) else ""
    found = shutil.which("claude") or ""
    if not found and MAC:                           # the desktop app brings its own
        hits = sorted((Path.home() / "Library/Application Support/Claude/claude-code").glob("*/*/claude.app/Contents/MacOS/claude"))
        found = str(hits[-1]) if hits else ""
    if not found:
        for cand in (Path.home() / ".local/bin/claude", Path.home() / ".claude/local/claude",
                     Path.home() / "AppData/Roaming/npm/claude.cmd", Path.home() / ".local/bin/claude.exe"):
            if cand.exists():
                found = str(cand)
                break
    return found


def resolve_state(cfg: dict) -> dict:
    """What the server needs to know before it sends the editor here."""
    installed = bool(resolve_app())
    running = installed and resolve_running()
    ready = running and (bridge_on() or scripting_on(cfg))
    cli = claude_bin(cfg)
    until, why = _EDIT["no_claude"]
    claude = bool(cli) and time.time() >= until
    if not cli:
        why = "Claude Code is not installed here."
    elif not resolve_mcp(cfg).get("command"):
        claude, why = False, "The DaVinci connector is not set up here (resolve_mcp in node.json)."
    return {"installed": installed, "running": running, "ready": ready, "claude": claude, "why": "" if claude else why}


def open_resolve() -> None:
    """Start DaVinci Resolve, at most every two minutes."""
    if time.time() - _EDIT["opened"] < 120:
        return
    _EDIT["opened"] = time.time()
    app = resolve_app()
    try:
        if MAC:
            subprocess.Popen(["open", "-g", app])
        elif WIN:
            os.startfile(app)                       # noqa: S606 - a fixed, installed program
        else:
            subprocess.Popen([app], start_new_session=True)
        log("opening DaVinci Resolve for the editor")
    except OSError as e:
        log(f"could not open DaVinci Resolve: {e}")


def start_bridge() -> None:
    """Switch the bridge on by clicking it in DaVinci's own menu (Workspace > Scripts > resolve_bridge).
    macOS only, needs Accessibility for this program, and is tried at most every 40 seconds. When it
    does not work the owner sees in the chat what to click."""
    if not MAC or time.time() - _EDIT.get("bridged", 0.0) < 40:
        return
    _EDIT["bridged"] = time.time()
    script = '''tell application "System Events" to tell process "Resolve"
  set scripts to menu 1 of menu item "Scripts" of menu 1 of menu bar item "Workspace" of menu bar 1
  repeat with entry in (every menu item of scripts)
    if name of entry contains "resolve_bridge" then
      click entry
      return "clicked"
    end if
  end repeat
  repeat with entry in (every menu item of scripts)
    try
      click (first menu item of menu 1 of entry whose name contains "resolve_bridge")
      return "clicked"
    end try
  end repeat
end tell'''
    try:
        out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=20)
        log("bridge: " + (out.stdout.strip() or out.stderr.strip() or "not found in the menu")[:160])
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"bridge: could not reach DaVinci's menu: {e}")


def job_folder_here(cfg: dict, job: str) -> str:
    """The video's folder as this computer sees it, or '' when the share is not connected."""
    roots = [cfg.get("videos_dir") or ""]
    if MAC:                                         # the film station on this Mac knows the same folder
        try:
            roots.append(json.loads((Path.home() / "Library/Application Support/PlutusFilm/settings.json").read_text()).get("videos", ""))
        except (OSError, ValueError):
            pass
    for r in filter(None, roots):
        if (Path(r) / job).is_dir():
            return str(Path(r) / job)
    return ""


NO_BUILTINS = "Bash,Read,Glob,Grep,Write,Edit,NotebookEdit,WebFetch,WebSearch,Task"


def claude_session(cfg: dict, prompt: str, work: Path, servers: dict, allowed: list[str], minutes: int,
                   resume: str = "", model: str = "", deny: str = "") -> dict:
    """Run one unattended Claude session and return what it printed as a dict (``is_error``, ``result``,
    ``session_id``). It may use only the MCP tools in ``allowed``: no shell, no files, no web of its own.
    The prompt goes in on stdin, because it can be longer than a command line may be."""
    work.mkdir(parents=True, exist_ok=True)
    conf = work / "mcp.json"
    conf.unlink(missing_ok=True)
    # It holds the Plutus token: private from the moment it exists.
    with os.fdopen(os.open(conf, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as fh:
        json.dump({"mcpServers": servers}, fh)
    cmd = [claude_bin(cfg), "-p", "--output-format", "json", "--mcp-config", str(conf), "--strict-mcp-config",
           "--allowedTools", ",".join(allowed), "--disallowedTools", NO_BUILTINS + ("," + deny if deny else "")]
    if resume:
        cmd += ["--resume", resume]
    if model:
        cmd += ["--model", model]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC")) and k != "PLUTUS_MCP_TOKEN"}
    try:
        r = subprocess.run(cmd, cwd=str(work), env=env, input=prompt, capture_output=True, text=True, timeout=minutes * 60)
    except subprocess.TimeoutExpired:
        return {"is_error": True, "timed_out": True, "result": f"I stopped after {minutes} minutes on this step."}
    except OSError as e:
        return {"is_error": True, "result": f"Claude could not be started here: {e}"}
    (work / "last.json").write_text(r.stdout[-200000:])
    for start in (0, r.stdout.find("\n{") + 1):
        try:
            data = json.loads(r.stdout[start:])
            if isinstance(data, dict):
                return data
        except ValueError:
            continue
    return {"is_error": True, "result": (r.stderr or r.stdout or "the session ended without an answer").strip()[-600:]}


def plutus_server(cfg: dict) -> dict:
    server: dict = {"type": "http", "url": cfg["plutus_mcp"]}
    if os.getenv("PLUTUS_MCP_TOKEN"):
        server["headers"] = {"Authorization": "Bearer " + os.environ["PLUTUS_MCP_TOKEN"]}
    return server


def trouble(res: dict) -> str:
    """'login', 'limit' or '' for a session that failed for a reason that is not the task's fault."""
    if not res.get("is_error"):
        return ""
    low = str(res.get("result") or "").lower()
    if "not logged in" in low or "/login" in low or "authenticate" in low or "oauth" in low:
        return "login"
    if res.get("api_error_status") == 429 or "usage limit" in low or "limit reached" in low:
        return "limit"
    return ""


def run_edit_turn(cfg: dict, turn: dict) -> dict:
    """One turn of the editor as a Claude session. Returns what to report: ok, text, session, again."""
    job = turn["task"]["job"]
    folder = job_folder_here(cfg, job)
    work = state_dir() / "edits" / re.sub(r"[^\w .-]+", "_", job)
    work.mkdir(parents=True, exist_ok=True)
    servers = {"plutus": plutus_server(cfg), "davinci-resolve": {"type": "stdio", **resolve_mcp(cfg)}}
    ui = HERE / "resolve_ui.py"
    if MAC and ui.is_file():                        # what scripting cannot reach: DaVinci's own menus and shortcuts
        servers["resolve-ui"] = {"type": "stdio", "command": sys.executable, "args": [str(ui)]}
    prompt = turn["prompt"].replace("{folder}", folder or "(not connected on this computer: say so, and ask for the share to be connected)")
    allowed = list(turn.get("allowed") or []) + ["mcp__davinci-resolve"] + (["mcp__resolve-ui"] if "resolve-ui" in servers else [])
    # None of DaVinci's own script-running tools: an unattended session must not do more than edit.
    deny = ("mcp__davinci-resolve__script_plugin,mcp__davinci-resolve__fuse_plugin,mcp__davinci-resolve__dctl,"
            "mcp__davinci-resolve__setup")

    def session(resume: str) -> dict:
        res = claude_session(cfg, prompt, work, servers, allowed, int(cfg["edit_minutes"]), resume,
                             MODEL_FLAG.get(turn.get("model", ""), ""), deny)
        if res.get("timed_out"):
            res["result"] += " Tell me to carry on, or what to change."
        return res

    res = session(turn.get("resume", ""))
    text = str(res.get("result") or "").strip()
    if turn.get("resume") and res.get("is_error") and re.search(r"no conversation found|session.*(not found|does not exist)", text, re.I):
        res = session("")                           # the old session is gone here: start from the log
        text = str(res.get("result") or "").strip()
    if trouble(res) == "login":
        how = f'Open a terminal on this computer and run:  "{claude_bin(cfg)}" /login'
        _EDIT["no_claude"] = (time.time() + 60, "Claude is not signed in here. " + how)
        first = _EDIT["told"] != "login"
        _EDIT["told"] = "login"
        return {"ok": False, "again": True, "text": ("Claude is not signed in on this computer, so I cannot start. " + how) if first else ""}
    if trouble(res) == "limit":
        _EDIT["no_claude"] = (time.time() + 900, "The Claude usage limit is reached. I carry on when it resets.")
        first = _EDIT["told"] != "limit"
        _EDIT["told"] = "limit"
        return {"ok": False, "again": True, "text": f"The Claude usage limit is reached ({text[:200]}). I carry on by myself when it resets." if first else ""}
    _EDIT["told"] = ""
    if res.get("is_error") or not text:
        return {"ok": False, "text": "Something went wrong on my side: " + (text or "the session ended without an answer")[:1500],
                "session": str(res.get("session_id") or "")}
    return {"ok": True, "text": text[-12000:], "session": str(res.get("session_id") or "")}


def edit_tick(cfg: dict) -> float:
    """Tell the server about DaVinci, do a turn if one waits. Returns seconds until the next look."""
    state = resolve_state(cfg)
    ask = json.loads(plutus(cfg, "edit_next", {"machine": cfg["machine"], "resolve_json": json.dumps(state)}) or "{}")
    if ask.get("open") and ask.get("waiting") and state["installed"] and not state["running"]:
        open_resolve()
    elif ask.get("open") and ask.get("waiting") and state["running"] and not state["ready"]:
        start_bridge()
    turn = ask if ask.get("task") else None
    if not turn:
        return 4.0 if ask.get("open") else 20.0
    log(f"editor: turn {turn['task']['id']} on {turn['task']['job']}")
    working = threading.Event()

    def alive() -> None:
        """A turn can take an hour. Keep saying this computer is here, or it shows as switched off."""
        while not working.wait(20):
            try:
                plutus(cfg, "edit_next", {"machine": cfg["machine"], "resolve_json": json.dumps(resolve_state(cfg)), "busy": True})
            except Exception:                       # noqa: BLE001 - a missed sign of life is not worth stopping for
                pass
    threading.Thread(target=alive, daemon=True).start()
    try:
        out = run_edit_turn(cfg, turn)
    except Exception as e:                          # noqa: BLE001 - the owner must hear about it in the chat
        out = {"ok": False, "text": f"Something went wrong on this computer: {e}"}
    finally:
        working.set()
    for attempt in range(4):                        # an answer that does not arrive leaves the chat on "working"
        try:
            plutus(cfg, "edit_report", {"task_id": turn["task"]["id"], "ok": bool(out.get("ok")), "text": out.get("text", ""),
                                        "session": out.get("session", ""), "again": bool(out.get("again"))})
            break
        except Exception as e:                      # noqa: BLE001
            log(f"editor: could not report turn {turn['task']['id']} (try {attempt + 1}): {e}")
            time.sleep(5 * (attempt + 1))
    return 1.0


def edit_loop(cfg: dict) -> None:
    while True:
        try:
            wait = edit_tick(cfg)
        except Exception as e:                      # noqa: BLE001 - keep looking
            log(f"editor: could not reach Plutus or finish the round: {e}")
            wait = 20.0
        time.sleep(wait)


# ── the studio's agents: conversations and work that only need the Plutus tools ──
def agent_kinds(cfg: dict) -> list[str]:
    """Which kinds of task this node takes. A laptop or desktop answers conversations; a server does everything."""
    return list(cfg.get("agent_kinds") or ([] if not (MAC or WIN) else ["chat", "intake", "desk_models", "desk_film", "desk_thumbs"]))


def agent_tick(cfg: dict) -> float:
    """Take one agent task from the server, run it as a session here, report it. Returns seconds until the next look."""
    if time.time() < _EDIT["no_claude"][0]:
        return 30.0                                 # signed out or out of usage: asked again in a while
    raw = plutus(cfg, "studio_next_task", {"agents_json": "[]", "machine": cfg["machine"], "with_session": True,
                                           "kinds_json": json.dumps(agent_kinds(cfg))})
    task = json.loads(raw or "{}")
    if not task or not task.get("session"):
        return 6.0
    sess = task["session"]
    log(f"agent: task {task['id']} ({task['kind']}) for {task['agent']}")
    res = claude_session(cfg, sess["prompt"], state_dir() / "agents" / f"{task['id']:06d}-{task['kind']}",
                         {"plutus": plutus_server(cfg)}, sess["allowed"], int(sess.get("timeout_min") or 20), model=sess.get("model", ""))
    text = str(res.get("result") or "").strip()
    why = trouble(res)
    if why:                                         # not the task's fault: hand it back, another machine may take it
        _EDIT["no_claude"] = (time.time() + (60 if why == "login" else 900),
                              "Claude is not signed in here." if why == "login" else "The Claude usage limit is reached.")
        out = {"status": "queued", "reason": ("Claude is not signed in on " if why == "login" else "Claude usage limit reached on ") + cfg["machine"]}
    elif res.get("is_error") or not text:
        out = {"status": "failed", "reason": (text or "the session ended without an answer")[:800]}
    else:
        m = re.search(r"^NOT REQUIRED:\s*(.+)$", text, re.M)
        out = {"status": "not_required", "reason": m.group(1).strip()[:800]} if m else {"status": "done", "result": text[-6000:]}
    for attempt in range(4):
        try:
            plutus(cfg, "studio_finish_task", {"task_id": task["id"], **out})
            break
        except Exception as e:                      # noqa: BLE001
            log(f"agent: could not report task {task['id']} (try {attempt + 1}): {e}")
            time.sleep(5 * (attempt + 1))
    return 1.0


def agent_loop(cfg: dict) -> None:
    while True:
        try:
            wait = agent_tick(cfg)
        except Exception as e:                      # noqa: BLE001 - keep looking
            log(f"agent: could not reach Plutus or finish the round: {e}")
            wait = 30.0
        time.sleep(wait)


def hosts_agents(cfg: dict) -> bool:
    return cfg["agents"] is True or (cfg["agents"] == "auto" and bool(claude_bin(cfg)))


def hosts_editor(cfg: dict) -> bool:
    return cfg["edit"] is True or (cfg["edit"] == "auto" and bool(resolve_app()))


HANDLERS = {"wake": do_wake, "comfy_test": do_comfy_test, "render_html": do_render_html}


# ── the loop ─────────────────────────────────────────────────────────────────
def power_off(cfg: dict) -> None:
    log("work is done and nobody is at the machine: shutting down in 60 seconds")
    if WIN:
        subprocess.run(["shutdown", "/s", "/t", "60", "/c", "Plutus: night work is done. Run 'shutdown /a' to cancel."])
    else:
        subprocess.run(["systemctl", "poweroff"])


def tick(cfg: dict, doing: str = "") -> str:
    """One round: report, ask, work. Returns 'job', 'idle' or 'poweroff'."""
    if cfg["report"]:
        plutus(cfg, "machine_report", {"machine": cfg["machine"], "specs_json": json.dumps(specs(cfg)),
                                       "doing": doing or " "})
    ask = json.loads(plutus(cfg, "node_next_job", {"machine": cfg["machine"], "kinds_json": json.dumps(cfg["kinds"]),
                                                   "boot_ts": boot_ts()}) or "{}")
    job = ask.get("job")
    if not job:
        if ask.get("may_power_off") and idle_seconds() >= cfg["idle_minutes"] * 60:
            return "poweroff"
        return "idle"
    kind = job["kind"]
    log(f"job {job['id']}: {kind}")
    if cfg["report"]:
        label = f"Testing {job['payload'].get('slug', '')} on this card" if kind == "comfy_test" else kind
        plutus(cfg, "machine_report", {"machine": cfg["machine"], "doing": label})
    try:
        if kind not in HANDLERS or kind not in cfg["kinds"]:
            raise RuntimeError(f"this node does not do {kind!r}")
        handler = HANDLERS[kind]
        result = handler(cfg, job["payload"], job["id"]) if kind == "render_html" else handler(cfg, job["payload"])
        ok = bool(result.get("ok", True))
    except Exception as e:
        result, ok = {"error": str(e)[:600]}, False
        log(f"job failed: {e}")
    plutus(cfg, "node_job_done", {"job_id": job["id"], "ok": ok, "result_json": json.dumps(result)[:19000]})
    return "job"


def main() -> int:
    return run(load_config(), len(sys.argv) > 1 and sys.argv[1] == "once")


def run(cfg: dict, once: bool = False) -> int:
    log(f"node {cfg['machine']} -> {cfg['plutus_mcp']} (does: {', '.join(cfg['kinds']) or 'reporting only'})")
    described = False
    if hosts_editor(cfg) and not once:
        threading.Thread(target=edit_loop, args=(cfg,), daemon=True).start()
        log("the Senior Editor can work here (DaVinci Resolve is installed)")
    if hosts_agents(cfg) and not once:
        threading.Thread(target=agent_loop, args=(cfg,), daemon=True).start()
        log("the studio's agents can work here (" + (", ".join(agent_kinds(cfg)) or "every kind of task") + ")")
    while True:
        try:
            if not described and cfg["report"] and (cfg["name"] or cfg["role"] or cfg["can"] or cfg["form"]):
                plutus(cfg, "machine_report", {"machine": cfg["machine"], "name": cfg["name"], "role": cfg["role"],
                                               "can_json": json.dumps(cfg["can"]) if cfg["can"] else "",
                                               "form": cfg["form"]})
                described = True
            state = tick(cfg)
        except Exception as e:
            state = "error"
            log(f"could not reach Plutus or finish the round: {e}")
        if once:
            print(state)
            return 0 if state != "error" else 1
        if state == "poweroff":
            power_off(cfg)
            time.sleep(300)
        elif state != "job":                       # after a job, ask again at once
            time.sleep(cfg["poll_seconds"])


if __name__ == "__main__":
    sys.exit(main())
