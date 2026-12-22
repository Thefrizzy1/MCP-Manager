"""core/jobs.py — the job board: one job per video folder on the NAS.

The YouTube folder on the NAS is the backbone. Every top-level folder named
``YYYYMMDD_Title`` is a job; folders starting with ``_`` or ``00_`` are shared
library material and never show up as jobs. Nothing in the video folders is ever
written by this module — the stage each job is at is *read off the files that
exist* (a SCRIPT.md, an ``edit`` folder, thumbnails in ``upload``), and the few
things files cannot say (published, a deadline, "archive this") live in
``data/jobs_state.json``.

Stages, in order: research, script, test, film, edit, packaging, publish, shorts.
A stage is ``done`` when a completion signal exists or a later stage has
evidence, ``active`` when it has evidence of its own, otherwise ``todo``. A
manual override in the state file always wins.
"""
from __future__ import annotations

import os
import re
import threading
import time
from datetime import date, datetime
from pathlib import Path

from core.atomic_json import read_json, write_json

STAGES = ("research", "script", "test", "film", "edit", "packaging", "publish", "shorts")
STAGE_LABELS = {
    "research": "Research", "script": "Script", "test": "Test", "film": "Film", "edit": "Edit",
    "packaging": "Packaging", "publish": "Publish", "shorts": "Shorts",
}
STATUSES = ("todo", "active", "done", "skipped")

_JOB_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})_(.+)$")
_VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".mxf"}
_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
_TEXT_EXT = {".md", ".txt", ".json", ".srt", ".csv"}
_SKIP_DIRS = {"_old", "node_modules", ".git", "__pycache__"}

# Top-level folder names (lower-cased) that count as evidence for a stage. Real
# folders are named by hand, typos included, so film is matched by keyword too.
_STAGE_DIRS = {
    "research": {"research"},
    # Trying the thing out before filming: test runs, benchmarks, generations.
    "test": {"test", "tests", "benchmarks", "results", "samples", "generations", "workflow",
             "workflows", "output"},
    "film": {"recordings", "ecordings", "obs", "obs recordings", "voice over", "voice",
             "audio", "video", "videos", "talking head", "source clips"},
    "edit": {"edit"},
    "packaging": {"upload"},
    "shorts": {"shorts"},
}
_FILM_KEYWORDS = ("record", "talking head", "voice", "screen", "filmed")
_STAGE_FILES = {
    "research": (re.compile(r"^(plan|research|inventory|review)\b.*\.(md|pdf|txt)$", re.I),),
    "test": (re.compile(r"^(results|benchmarks?|test)\b.*\.(md|pdf|txt|json)$", re.I),),
    "script": (re.compile(r"^(script|filming|read off|one sheet|graphics timing)\b.*\.(md|pdf|txt)$", re.I),),
    "edit": (re.compile(r".*\.fcpxml$", re.I), re.compile(r"^subtitles\.", re.I)),
}
_FINAL_EXPORT = re.compile(r"(\((1080p|4k|2160p|final)\)|\bexport\b.*|\bfinal\b.*)\.(mp4|mov)$", re.I)
_UPLOAD_PACK = re.compile(r"^upload pack\b.*\.md$", re.I)
_BIG_VIDEO = 50 * 1024 * 1024      # a video this size in upload/ is the export, not a test clip
_SCAN_CAP = 600            # files looked at per stage folder; enough for dates, bounded on SMB
ARCHIVE_AFTER_DAYS = 30    # untouched this long => out of the active view
_CACHE_TTL = 120.0
_cache: dict = {"ts": 0.0, "root": "", "jobs": []}
_SCAN_LOCK = threading.RLock()      # taken before studio's lock, never the other way round


# Colour labels for videos. The list is editable (data/jobs_labels.json); these are the defaults.
# ``match``: words that put a video under this label when its folder name has one
# of them. ``fallback``: the label for everything nothing else matched. The first
# matching label in list order wins; a label set by hand always wins.
DEFAULT_LABELS = [
    {"id": "sponsored", "name": "Sponsored", "color": "#ff6347", "match": ["sponsor"]},
    {"id": "model", "name": "Model review", "color": "#8b5cf6",
     "match": ["ltx", "wan", "qwen", "flux", "minimax", "h3", "scail", "krea", "z-image", "hunyuan",
               "ideogram", "kandinsky", "sdxl", "sd3", "chroma", "hidream", "lora", "gguf", "seedvr",
               "genjutsu", "relight"]},
    {"id": "general", "name": "General", "color": "#22a559", "fallback": True},
]


def auto_label(title: str, rows: list[dict]) -> str:
    """The label a folder name earns by itself, or ''."""
    words = set(re.findall(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", title.lower()))
    flat = title.lower()
    for r in rows:
        for m in r.get("match") or []:
            m = str(m).lower()
            if m in words or (len(m) >= 5 and m in flat) or any(w.startswith(m) and w[len(m):].replace(".", "").isdigit() for w in words):
                return r["id"]
    return next((r["id"] for r in rows if r.get("fallback")), "")


def _labels_path(root: Path) -> Path:
    return Path(root) / "data" / "jobs_labels.json"


def labels(root: Path) -> list[dict]:
    data = read_json(_labels_path(root), None)
    if isinstance(data, list) and data and all(isinstance(x, dict) and x.get("id") for x in data):
        return data
    return [dict(x) for x in DEFAULT_LABELS]


def save_labels(root: Path, rows: list[dict]) -> list[dict]:
    """Replace the label list. Ids are kept stable so tagged videos keep their label."""
    out, seen = [], set()
    for r in rows:
        lid = re.sub(r"[^a-z0-9-]+", "-", str(r.get("id") or r.get("name") or "").lower()).strip("-")
        color = str(r.get("color") or "")
        if not lid or lid in seen:
            continue
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValueError(f"colour of {lid!r} must look like #8b5cf6")
        seen.add(lid)
        row = {"id": lid, "name": str(r.get("name") or lid)[:40], "color": color}
        if r.get("match"):
            row["match"] = [str(m).lower()[:40] for m in r["match"]][:60]
        if r.get("fallback"):
            row["fallback"] = True
        out.append(row)
    if not out:
        raise ValueError("at least one label is required")
    write_json(_labels_path(root), out)
    _cache["ts"] = 0.0
    return out


def youtube_root() -> Path:
    """Where the NAS YouTube folder is mounted inside this process."""
    return Path(os.getenv("YOUTUBE_ROOT", "/data/youtube"))


def _state_path(root: Path) -> Path:
    return Path(root) / "data" / "jobs_state.json"


def _activity_path(root: Path) -> Path:
    return Path(root) / "data" / "jobs_activity.json"


def load_state(root: Path) -> dict:
    data = read_json(_state_path(root), {})
    return data if isinstance(data, dict) else {}


def _visible(name: str) -> bool:
    return not name.startswith(".") and name.lower() not in _SKIP_DIRS


def _walk_mtimes(folder: Path, depth: int = 2) -> tuple[int, float, float]:
    """(file count, oldest mtime, newest mtime) under ``folder``, bounded."""
    count, lo, hi = 0, 0.0, 0.0
    stack = [(folder, 0)]
    while stack and count < _SCAN_CAP:
        cur, d = stack.pop()
        try:
            entries = list(os.scandir(cur))
        except OSError:
            continue
        for e in entries:
            if not _visible(e.name):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if d < depth:
                        stack.append((Path(e.path), d + 1))
                    continue
                m = e.stat().st_mtime
            except OSError:
                continue
            count += 1
            lo = m if not lo or m < lo else lo
            hi = m if m > hi else hi
            if count >= _SCAN_CAP:
                break
    return count, lo, hi


def _stage_of_dir(name: str) -> str | None:
    low = name.lower().strip()
    for stage, names in _STAGE_DIRS.items():
        if low in names:
            return stage
    if any(k in low for k in _FILM_KEYWORDS):
        return "film"
    return None


def _stage_of_file(name: str) -> str | None:
    for stage, patterns in _STAGE_FILES.items():
        if any(p.match(name) for p in patterns):
            return stage
    if Path(name).suffix.lower() in _VIDEO_EXT:
        return "film"          # raw camera / OBS files dropped at the top of the folder
    return None


def _pick_thumbnails(upload: Path) -> list[str]:
    """Thumbnail candidates in upload/ (and one folder below it, where drafts
    are often kept), best guess first."""
    imgs: list[tuple[str, os.DirEntry]] = []
    try:
        for e in os.scandir(upload):
            if not _visible(e.name):
                continue
            if e.is_file() and Path(e.name).suffix.lower() in _IMAGE_EXT:
                imgs.append((f"upload/{e.name}", e))
            elif e.is_dir(follow_symlinks=False) and "thumb" in e.name.lower():
                for f in os.scandir(e.path):
                    if f.is_file() and _visible(f.name) and Path(f.name).suffix.lower() in _IMAGE_EXT:
                        imgs.append((f"upload/{e.name}/{f.name}", f))
    except OSError:
        return []

    def rank(item):
        rel, e = item
        low = e.name.lower()
        pri = (0 if low.startswith("thumbnail") else 1 if "fav" in low or "final" in low
               else 2 if low.startswith("thumb") else 3)
        return (pri + (2 if rel.count("/") > 1 else 0), -e.stat().st_mtime)

    return [rel for rel, _e in sorted(imgs, key=rank)[:12]]


_STOP = {"the", "a", "an", "of", "on", "in", "to", "for", "and", "vs", "my", "your", "i", "with",
         "part", "new", "first", "impressions", "video", "videos", "sponsored", "how", "free",
         "is", "it", "this", "that", "at", "by", "from", "me", "you", "we", "be", "or",
         # filler that differs between a working title and the published one
         "as", "so", "ve", "have", "has", "many", "every", "all", "actually", "really", "just",
         "till", "until"}


def _video_id(url: str) -> str:
    """The 11-character id out of a youtu.be / watch / shorts URL, or ''."""
    m = re.search(r"(?:youtu\.be/|[?&]v=|/shorts/|/embed/)([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else ""


def _tokens(text: str) -> list[str]:
    out = []
    for t in re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", (text or "").lower()):
        t = t[:-1] if len(t) > 3 and t.endswith("s") else t
        if t not in _STOP and len(t) > 1:
            out.append(t)
    return out


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))


def _uploads_path(root: Path) -> Path:
    return Path(root) / "data" / "jobs_uploads.json"


def load_uploads(root: Path) -> dict:
    data = read_json(_uploads_path(root), {})
    return data if isinstance(data, dict) and isinstance(data.get("videos"), list) \
        else {"ts": 0, "videos": [], "channel": ""}


def save_uploads(root: Path, channel: str, videos: list[dict]) -> dict:
    """Store the channel's uploads (id, title, published, kind) for publish matching."""
    rows = [{"id": v.get("id", ""), "title": v.get("title", ""),
             "published": (v.get("published") or "")[:10], "kind": v.get("kind", "video"),
             "views": v.get("views"), **({"duration": v["duration"]} if v.get("duration") else {})}
            for v in videos if v.get("id")]
    data = {"ts": int(time.time()), "channel": channel, "videos": rows}
    write_json(_uploads_path(root), data)
    _cache["ts"] = 0.0
    _cache["matches_stale"] = True
    return data


def _pack_text(folder: Path) -> str:
    """The newest UPLOAD PACK in upload/: it lists the candidate titles."""
    up = folder / "upload"
    try:
        packs = [e for e in os.scandir(up) if e.is_file() and _UPLOAD_PACK.match(e.name)]
    except OSError:
        return ""
    if not packs:
        return ""
    newest = max(packs, key=lambda e: e.stat().st_mtime)
    try:
        with open(newest.path, encoding="utf-8", errors="replace") as fh:
            return fh.read(40_000)
    except OSError:
        return ""


# ── Matching uploads to jobs ────────────────────────────────────────────────
# A wrong match is worse than a missing one: it marks a video published and
# sends its folder to the archive. So a pair is only made on an explicit link
# (pinned by hand, or a URL in the folder's files) or on strong evidence that
# holds in both directions with a clear margin over the runner-up.

# Words nearly every title on an AI channel has: they say little about which video it is.
_GENERIC = {"ai", "local", "locally", "model", "comfyui", "vram", "free", "gpu", "rtx", "3060",
            "3050", "12gb", "4gb", "8gb", "16gb", "workflow", "run", "test", "tested", "laptop",
            "pc", "gguf", "image", "setup", "full", "short"}
_MATCH_MIN = 0.6           # share of the folder's (weighted) words the upload title must have
_MATCH_MARGIN = 0.08       # lead the best pair needs over the runner-up, both ways
_MATCH_WINDOW = 100        # days after the folder's start an upload may still be this job
_LINK_FILE = re.compile(r"(youtube|published|publish|live|link|url)", re.I)
_LINK_LINE = re.compile(r"^\W*(published|publish url|live|live url|live at|youtube|youtube url|"
                        r"video url|final url|url|link)\s*[:=]", re.I)
_YT_ID = re.compile(r"(?:youtu\.be/|[?&]v=|/shorts/|/embed/)([A-Za-z0-9_-]{11})")
_LINE_LEAD = re.compile(r"^[\s#>*\-–•|`\"'“”\d.()\[\]]+|^\s*(?:title|option|titel)s?\s*\d*\s*[:.)\-]\s*", re.I)


def _is_short(v: dict) -> bool:
    if v.get("kind") == "short" or "#short" in (v.get("title") or "").lower():
        return True
    try:
        return 0 < float(v.get("duration") or 0) <= 62
    except (TypeError, ValueError):
        return False


def _folder_kind(name: str, label: str = "") -> str:
    """'short' when the folder says so itself, else '' (not knowable)."""
    if re.search(r"\bshorts?\b", name.replace("_", " "), re.I) or label.lower() in ("short", "shorts"):
        return "short"
    return ""


def _weights(texts: list[str]) -> dict[str, float]:
    """How much each word says about which video it is (0..1).

    Channel-wide filler is down-weighted twice: by a fixed list, and by how many
    of the channel's titles and folders carry the word (IDF) once there are
    enough of them for that to mean something.
    """
    import math
    docs = [set(_tokens(t)) for t in texts if t]
    n = len(docs)
    df: dict[str, int] = {}
    for d in docs:
        for t in d:
            df[t] = df.get(t, 0) + 1
    out = {}
    for t, k in df.items():
        w = 0.3 if t in _GENERIC else 1.0
        if n >= 8:
            w *= min(1.0, max(0.15, 1.5 * math.log(n / k) / math.log(n)))
        out[t] = w
    return out


def _clean_line(line: str) -> str:
    prev = None
    while prev != line:
        prev = line
        line = _LINE_LEAD.sub("", line)
    return re.sub(r"\(\s*\d+\s*(chars?|characters)\s*\)\s*$", "", line.strip(" *_`\"'“”"), flags=re.I)


def _pack_lines(pack: str) -> list[str]:
    return [c for c in (_clean_line(x) for x in re.split(r"\n|\\n", pack or "")[:800]) if c]


def _pack_hit(lines: list[tuple[str, set[str]]], vnorm: str, vt: set[str], w: dict[str, float]) -> str:
    """'exact' when the upload's title is a line of the pack, 'near' when a line is almost it.

    Only whole lines count. A pack that merely mentions another video in a
    sentence, or happens to contain every word of its title somewhere, says nothing.
    """
    words = len(vnorm.split())
    if words < 2:
        return ""
    near = False
    for lnorm, lt in lines:
        if lnorm == vnorm:
            return "exact"
        if words >= 4 and vnorm in lnorm and len(lnorm.split()) - words <= 3:
            return "exact"
        if not near and len(vt) >= 3:
            union = sum(w.get(t, 1.0) for t in vt | lt)
            near = bool(union) and sum(w.get(t, 1.0) for t in vt & lt) / union >= 0.8
    return "near" if near else ""


def folder_links(folder: Path, pack: str = "") -> list[str]:
    """YouTube ids this folder names as *its* video: a link file, or a labelled line in the pack.

    Links inside a description (to other videos, playlists, the main video of a
    Short) are not that, so only ``Published: <url>`` style lines and small
    files named like a link (``youtube.url``, ``published.txt``) are read.
    """
    ids: list[str] = []
    for line in re.split(r"\n|\\n", pack or ""):
        if _LINK_LINE.match(line):
            ids += _YT_ID.findall(line)
    for sub in ("", "upload"):
        try:
            entries = list(os.scandir(folder / sub if sub else folder))
        except OSError:
            continue
        for e in entries[:_SCAN_CAP]:
            ext = Path(e.name).suffix.lower()
            if not e.is_file() or not _visible(e.name):
                continue
            if ext in (".url", ".webloc") or (ext in (".txt", ".md") and _LINK_FILE.search(Path(e.name).stem)
                                              and not _UPLOAD_PACK.match(e.name)):
                try:
                    if e.stat().st_size > 20_000:
                        continue
                    with open(e.path, encoding="utf-8", errors="replace") as fh:
                        ids += _YT_ID.findall(fh.read())
                except OSError:
                    continue
    return list(dict.fromkeys(ids))


def _days(n: int) -> str:
    return "the same day" if n == 0 else f"{abs(n)} day{'s' if abs(n) != 1 else ''} {'after' if n > 0 else 'before'}"


# ── how long a folder's finished video is ────────────────────────────────────
_RAW_CLIP = re.compile(r"^(\d{4}-\d\d-\d\d \d\d-\d\d-\d\d|[A-Z0-9_]{3,5}\d{4})\b.*\.(mp4|mov)$", re.I)   # station takes, camera files
_TITLE_WINDOW = 60         # days: beyond this only the folder's complete name in the title counts
_LENGTH_SLACK = 1.5        # seconds an export may differ from what YouTube reports for it
_LENGTH_WINDOW = 30        # days after the folder's start within which an equal length counts


def _lengths_path(root: Path) -> Path:
    return Path(root) / "data" / "jobs_lengths.json"


def movie_seconds(path: Path) -> float:
    """How long an MP4 or MOV is, read from the file's own header (the ``mvhd`` box inside ``moov``).
    Nothing needs to be installed for it, and only a few small reads are made, also over a network
    share. 0.0 when the file is not such a movie or is cut off."""
    import struct
    try:
        with open(path, "rb") as fh:
            end = os.fstat(fh.fileno()).st_size

            def boxes(start: int, stop: int):
                pos = start
                while pos + 8 <= stop:
                    fh.seek(pos)
                    head = fh.read(16)
                    if len(head) < 8:
                        return
                    size, kind = struct.unpack(">I4s", head[:8])
                    body = pos + 8
                    if size == 1 and len(head) == 16:           # a 64-bit size follows
                        size, body = struct.unpack(">Q", head[8:16])[0], pos + 16
                    elif size == 0:                             # runs to the end of the file
                        size = stop - pos
                    if size < 8:
                        return
                    yield kind, body, min(pos + size, stop)
                    pos += size

            for kind, body, stop in boxes(0, end):
                if kind != b"moov":
                    continue
                for inner, at, _stop in boxes(body, stop):
                    if inner == b"mvhd":
                        fh.seek(at)
                        raw = fh.read(32)
                        if raw[:1] == b"\x01":
                            scale, length = struct.unpack(">IQ", raw[20:32])
                        else:
                            scale, length = struct.unpack(">II", raw[12:20])
                        return length / scale if scale else 0.0
    except (OSError, struct.error):
        pass
    return 0.0


def export_lengths(folder: Path, cache: dict, probe=None) -> list[float]:
    """Seconds of each video in a folder that could be its export: the big video files at the top
    of the folder and in ``upload``, camera clips and station takes left out. A video's length is
    the one thing a working title cannot get wrong, so it finds the upload when the names differ.
    ``cache`` maps "path|size|mtime" to seconds, so a file is measured once."""
    probe = probe or movie_seconds
    found: list[tuple[int, Path, str]] = []
    for d in (folder, folder / "upload"):
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            if not e.is_file() or Path(e.name).suffix.lower() not in (".mp4", ".mov") or not _visible(e.name) \
                    or _RAW_CLIP.match(e.name):
                continue
            st = e.stat()
            if st.st_size >= _BIG_VIDEO:
                found.append((st.st_size, Path(e.path), f"{e.path}|{st.st_size}|{int(st.st_mtime)}"))
    out = []
    for _size, path, key in sorted(found, reverse=True)[:8]:
        if key not in cache:
            cache[key] = round(probe(path), 2)
        if cache[key] > 20:
            out.append(cache[key])
    return out


def match_report(candidates: list[dict], videos: list[dict]) -> dict[str, dict]:
    """Pair the channel's uploads with jobs, and say why. Each is used once.

    ``candidates`` are ``{"id", "start", "title", "pack"}`` plus, optionally,
    ``pin`` (a video id set by hand, or "none"), ``links`` (ids found in the
    folder's files) and ``kind`` ("short" when the folder is known to be one).

    Returns, per job id, ``{"video", "reason", "why", "candidates"}``. ``reason``
    is "pinned", "link", "pack" or "title" for a match, "unlinked" when it was
    switched off by hand, "ambiguous" or "" for none. Order of trust:

    1. A pin set by hand.
    2. A link in the folder's own files, unless the upload plainly belongs to
       another folder or is the wrong kind.
    3. The length: a video file in the folder (``lengths``, in seconds) that is exactly as long
       as one upload, published after the folder was started, when that pairing is the only
       one possible for both. This finds a video whose final title is nothing like its folder.
    4. The title: the folder's distinctive words in the upload's title (or the
       exact title as a line of the upload pack), published on or after the
       folder's start, and the best pair for both the folder and the upload by a
       clear margin. Anything less is no match; the candidates are listed.
    """
    vids = [v for v in videos if v.get("id") and v.get("title")]
    by_id = {v["id"]: v for v in vids}
    out: dict[str, dict] = {c["id"]: {"video": None, "reason": "", "why": "", "candidates": []}
                            for c in candidates}
    used: set[str] = set()
    open_jobs: dict[str, dict] = {}
    for c in candidates:
        pin = c.get("pin") or ""
        if pin == "none":
            out[c["id"]].update(reason="unlinked", why="Unlinked by hand: no upload is matched to this folder.")
        elif pin and pin not in used:
            out[c["id"]].update(video=by_id.get(pin) or {"id": pin, "title": "", "published": "",
                                                          "kind": "video", "views": None},
                                reason="pinned", why="Pinned by hand.")
            used.add(pin)
            continue
        open_jobs[c["id"]] = c          # an unlinked job still gets its candidates listed

    w = _weights([v["title"] for v in vids] + [c["title"] for c in candidates])

    def wsum(tokens) -> float:
        return sum(w.get(t, 1.0) for t in tokens)

    vinfo = {}
    for v in vids:
        try:
            vdate = date.fromisoformat(v["published"]) if v.get("published") else None
        except ValueError:
            vdate = None
        vinfo[v["id"]] = (set(_tokens(v["title"])), _norm(v["title"]), vdate, _is_short(v))

    # Every plausible pair, scored. ``ok`` = strong enough to be a match by itself.
    pairs: dict[str, dict[str, dict]] = {}
    for jid, c in open_jobs.items():
        jt = set(_tokens(c["title"]))
        jw = wsum(jt)
        lines = [(_norm(x), set(_tokens(x))) for x in _pack_lines(c.get("pack") or "")]
        lines = [x for x in lines if x[0]]
        try:
            start = date.fromisoformat(c["start"])
        except (ValueError, KeyError, TypeError):
            start = None
        row: dict[str, dict] = {}
        for v in vids:
            vt, vnorm, vdate, short = vinfo[v["id"]]
            if v["id"] in used:
                continue
            kind = c.get("kind") or ""
            if (kind == "short" and not short) or (kind == "video" and short):
                continue
            gap = (vdate - start).days if vdate and start else None
            dated_ok = gap is None or -1 <= gap <= _MATCH_WINDOW
            shared = jt & vt
            cov_f = wsum(shared) / jw if jw else 0.0
            cov_v = wsum(shared) / wsum(vt) if vt else 0.0
            distinct = [t for t in shared if w.get(t, 1.0) >= 0.5]
            pack = _pack_hit(lines, vnorm, vt, w) if lines else ""
            title_ok = (len(shared) >= min(2, len(jt)) and cov_f >= _MATCH_MIN and bool(distinct)
                        if jt else False)
            if title_ok and gap is None and (cov_f < 0.99 or len(shared) < 2):
                title_ok = False      # no date to check it against: only a complete name counts
            if title_ok and len(jt) == 1 and not (gap is not None and 0 <= gap <= 21):
                title_ok = False      # one shared word needs the dates right on each other
            if title_ok and gap is not None and gap > _TITLE_WINDOW and cov_f < 0.99:
                title_ok = False      # shared words months apart: an old folder on the same subject, not this video
            if title_ok and short and not kind and cov_v < _MATCH_MIN:
                title_ok = False      # a Short only takes a folder that is named like it
            pack_ok = pack == "exact" or (pack == "near" and gap is not None)
            base = 1.5 if pack == "exact" else 1.1 if pack_ok else cov_f if title_ok else 0.0
            ok = bool(base) and dated_ok
            near = 0.3 * max(0.0, 1 - abs(gap) / 45) if gap is not None and dated_ok else 0.0
            score = (base or cov_f * 0.5) + (0.2 * cov_f if pack_ok else 0) + 0.15 * cov_v + near
            if not ok and not distinct and cov_f < 0.3 and not pack:
                continue
            if pack_ok:
                why = ("Its exact title is a line in this folder's upload pack" if pack == "exact"
                       else "A title in this folder's upload pack is nearly its title")
                reason = "pack"
            else:
                why = (f"{round(cov_f * 100)}% of the folder's name is in its title"
                       + (f" ({', '.join(sorted(shared, key=lambda t: -w.get(t, 1.0))[:5])})" if shared else ""))
                reason = "title"
            if gap is not None:
                why += f"; live {_days(gap)} the folder was started"
                if not dated_ok:
                    why += " (outside the plausible window)"
            else:
                why += "; no publish date known"
            row[v["id"]] = {"ok": ok, "score": round(score, 4), "reason": reason, "why": why,
                            "cov_f": cov_f, "title_ok": title_ok and dated_ok, "short": short}
        # A folder is a long-form video unless it says otherwise: Shorts are only
        # looked at when no long-form upload fits it.
        if not c.get("kind") and any(p["ok"] and not p["short"] for p in row.values()):
            for p in row.values():
                if p["short"]:
                    p["ok"] = False
        pairs[jid] = row

    def take(jid: str, vid: str, reason: str, why: str) -> None:
        out[jid].update(video=by_id[vid], reason=reason, why=why)
        used.add(vid)
        open_jobs.pop(jid, None)

    unlinked = {jid for jid, r in out.items() if r["reason"] == "unlinked"}

    # 2. Links in the folder's own files.
    claims: dict[str, list[str]] = {}
    for jid, c in open_jobs.items():
        if jid in unlinked:
            continue
        ids = [i for i in dict.fromkeys(c.get("links") or []) if i in by_id and i not in used]
        if len(ids) != 1:
            continue                  # none, or several: the files do not single one out
        short = vinfo[ids[0]][3]
        kind = c.get("kind") or ""
        if (kind == "short" and not short) or (kind == "video" and short):
            continue
        claims.setdefault(ids[0], []).append(jid)
    for vid, jids in claims.items():
        named = [j for j in pairs if j not in unlinked and pairs[j].get(vid, {}).get("title_ok")]
        if len(jids) > 1:
            jids = [j for j in jids if j in named]
        if len(jids) != 1:
            continue
        if named and jids[0] not in named:
            continue                  # another folder is named after this upload: the link is a mention
        take(jids[0], vid, "link", "A link to it is in this folder's files.")

    # 3. The export in the folder is exactly as long as one upload. The folder's kind is not asked:
    # a folder named "... shorts" can hold a long video about Shorts, and lengths do not lie.
    fits: dict[str, dict[str, int]] = {}            # upload -> {job: days from folder start to publish}
    for jid, c in open_jobs.items():
        if jid in unlinked or not c.get("lengths"):
            continue
        try:
            start = date.fromisoformat(c["start"])
        except (ValueError, KeyError, TypeError):
            continue
        for v in vids:
            vdate, secs = vinfo[v["id"]][2], v.get("duration") or 0
            # Without a publish date an equal length alone is not proof; nor is one far from the folder's date.
            if v["id"] in used or not secs or not vdate or not -1 <= (vdate - start).days <= _LENGTH_WINDOW:
                continue
            if any(abs(float(n) - secs) <= _LENGTH_SLACK for n in c["lengths"]):
                fits.setdefault(v["id"], {})[jid] = (vdate - start).days
    per_job: dict[str, int] = {}
    for by_job in fits.values():
        for jid in by_job:
            per_job[jid] = per_job.get(jid, 0) + 1
    for vid, by_job in sorted(fits.items(), key=lambda kv: len(kv[1])):
        # A folder whose video is as long as two uploads (a run of Shorts) proves nothing by length.
        live = {j: g for j, g in by_job.items() if j in open_jobs and per_job[j] == 1}
        if not live:
            continue
        if len(live) > 1:
            # The same export copied into two folders: only the folder named like the upload may take it.
            named = [j for j in live if pairs.get(j, {}).get(vid, {}).get("cov_f", 0.0) >= 0.3]
            if len(named) != 1:
                continue
            live = {named[0]: live[named[0]]}
        jid = next(iter(live))
        m, sec = divmod(int(by_id[vid]["duration"]), 60)
        take(jid, vid, "length", f"A video in this folder is exactly as long as it ({m}:{sec:02d}).")

    # 4. Title and upload pack: mutual best, with a margin, until nothing changes.
    def best(scores: list[tuple[float, str]]) -> str | None:
        scores.sort(reverse=True)
        if not scores:
            return None
        if len(scores) > 1 and scores[0][0] - scores[1][0] < _MATCH_MARGIN:
            return None
        return scores[0][1]

    changed = True
    while changed:
        changed = False
        live = [j for j in open_jobs if j not in unlinked]
        for jid in live:
            vid = best([(p["score"], v) for v, p in pairs[jid].items() if p["ok"] and v not in used])
            if not vid:
                continue
            # A claim made only through the pack loses to a folder named after the upload.
            rivals = [(pairs[j][vid]["score"], j) for j in live if pairs[j].get(vid, {}).get("ok")]
            if not pairs[jid][vid]["title_ok"] and any(
                    pairs[j][vid]["title_ok"] for _s, j in rivals if j != jid):
                continue
            if best(rivals) != jid:
                continue
            p = pairs[jid][vid]
            take(jid, vid, p["reason"], p["why"] + ". Best fit both ways by a clear margin.")
            changed = True
            break

    for jid, row in pairs.items():
        res = out[jid]
        ranked = sorted(row.items(), key=lambda kv: kv[1]["score"], reverse=True)
        res["candidates"] = [
            {"id": vid, "title": by_id[vid]["title"], "date": by_id[vid].get("published", ""),
             "kind": "short" if p["short"] else "video", "score": round(p["score"], 2), "why": p["why"],
             "taken": vid in used and (res["video"] or {}).get("id") != vid}
            for vid, p in ranked[:6]]
        if not res["video"] and not res["reason"]:
            strong = [vid for vid, p in ranked if p["ok"] and vid not in used]
            if strong:
                res.update(reason="ambiguous", why="More than one upload fits about equally well, or the "
                           "best one fits another folder as well. Pick the right one.")
    return out


def match_uploads(candidates: list[dict], videos: list[dict]) -> dict[str, dict]:
    """``{job id: upload}`` for every job that has a sure match. See match_report."""
    return {jid: r["video"] for jid, r in match_report(candidates, videos).items() if r["video"]}


def _match_report(root: Path, dirs: dict[str, tuple[Path, str]], state: dict | None = None) -> dict[str, dict]:
    videos = load_uploads(root)["videos"]
    state = load_state(root) if state is None else state
    cands = []
    measured = read_json(_lengths_path(root), {})
    measured = measured if isinstance(measured, dict) else {}
    before = len(measured)
    for name, (path, _where) in dirs.items():
        m = _JOB_RE.match(name)
        if not m:
            continue
        try:
            start = date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        except ValueError:
            continue
        st = state.get(name) or {}
        # A URL saved by hand reserves that upload: no other folder may take it.
        pin = st.get("publish_pin") or _video_id(st.get("publish_url") or "")
        if not pin and st.get("publish_match") is False:
            pin = "none"
        if not videos and not pin:
            continue
        pack = _pack_text(path) if videos else ""
        cands.append({"id": name, "start": start, "title": m[4].replace("_", " "), "pack": pack,
                      "pin": pin, "links": folder_links(path, pack) if videos and pin != "none" and not pin else [],
                      "kind": _folder_kind(name, str(st.get("label") or "")),
                      "lengths": export_lengths(path, measured) if videos and not pin else []})
    if len(measured) != before:
        write_json(_lengths_path(root), measured)
    return match_report(cands, videos) if cands else {}


def _all_matches(root: Path, dirs: dict[str, tuple[Path, str]]) -> dict[str, dict]:
    return {jid: r["video"] for jid, r in _match_report(root, dirs).items() if r["video"]}


OPEN_DIR, ARCHIVE_DIR = "01_Open_Jobs", "02_Archive"


def job_dirs(yt: Path) -> dict[str, tuple[Path, str]]:
    """Every job folder by name, with where it sits: flat, open or archive.

    Two layouts are understood. Flat: dated folders directly in the root. Sorted:
    ``01_Open_Jobs/<job>`` and ``02_Archive/<year>/<month>/<job>`` (a job directly
    under the year also counts). Anything else, such as a library or a misc
    folder, is not a job wherever it has a date in its name.
    """
    out: dict[str, tuple[Path, str]] = {}

    def take(parent: Path, where: str) -> None:
        try:
            for e in os.scandir(parent):
                if e.is_dir(follow_symlinks=False) and _JOB_RE.match(e.name):
                    out.setdefault(e.name, (Path(e.path), where))
        except OSError:
            pass

    take(yt / OPEN_DIR, "open")
    arch = yt / ARCHIVE_DIR
    try:
        years = [e for e in os.scandir(arch) if e.is_dir(follow_symlinks=False)]
    except OSError:
        years = []
    for y in years:
        take(Path(y.path), "archive")
        try:
            for m in os.scandir(y.path):
                if m.is_dir(follow_symlinks=False) and not _JOB_RE.match(m.name):
                    take(Path(m.path), "archive")
        except OSError:
            pass
    take(yt, "flat")
    return out


def scan_job(folder: Path, state: dict | None = None, video: dict | None = None,
             where: str = "flat", label_rows: list[dict] | None = None,
             marks: dict[str, str] | None = None, match: dict | None = None) -> dict | None:
    """Read one video folder into a job record. None if it is not a job folder."""
    m = _JOB_RE.match(folder.name)
    if not m or not folder.is_dir():
        return None
    try:
        start = date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None
    st = (state or {}).get(folder.name) or {}
    title = m[4].replace("_", " ").strip()

    ev: dict[str, dict] = {s: {"files": 0, "first": 0.0, "last": 0.0, "items": []} for s in STAGES}

    def add(stage: str, label: str, n: int, lo: float, hi: float) -> None:
        if not n:
            return
        e = ev[stage]
        e["files"] += n
        e["first"] = lo if not e["first"] or (lo and lo < e["first"]) else e["first"]
        e["last"] = max(e["last"], hi)
        if len(e["items"]) < 8:
            e["items"].append(label)

    script = final_export = ""
    upload_pack = False
    top_files: list[str] = []
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
    except OSError:
        return None
    for e in entries:
        if not _visible(e.name):
            continue
        if e.is_dir(follow_symlinks=False):
            stage = _stage_of_dir(e.name)
            if stage:
                add(stage, e.name + "/", *_walk_mtimes(Path(e.path)))
            continue
        top_files.append(e.name)
        stage = _stage_of_file(e.name)
        if stage:
            mt = e.stat().st_mtime
            add(stage, e.name, 1, mt, mt)
        if e.name.lower() == "script.md":
            script = e.name

    # The finished cut: a named export in edit/ or upload/, or any big video in upload/.
    for sub_dir in ("edit", "upload"):
        try:
            found = sorted((e for e in os.scandir(folder / sub_dir) if e.is_file()
                            and Path(e.name).suffix.lower() in _VIDEO_EXT
                            and (_FINAL_EXPORT.search(e.name)
                                 or (sub_dir == "upload" and e.stat().st_size >= _BIG_VIDEO))),
                           key=lambda e: e.stat().st_mtime)
        except OSError:
            continue
        if found:
            final_export = f"{sub_dir}/{found[-1].name}"
    thumbs = _pick_thumbnails(folder / "upload")
    upload_pack = bool(_pack_text(folder))
    # Live on the channel: a URL saved by hand wins, else the matched upload.
    if st.get("publish_match") is False:
        video = None
    publish_url = st.get("publish_url") or (f"https://youtu.be/{video['id']}" if video else "")
    vid = _video_id(st.get("publish_url") or "") or (video["id"] if video else "")

    signals = {
        "edit": bool(final_export),
        "packaging": bool(thumbs) and upload_pack,
        "publish": bool(publish_url),
    }
    overrides = st.get("stages") or {}
    stages = []
    later_evidence = False
    for s in reversed(STAGES):
        e = ev[s]
        has = e["files"] > 0
        if s == "publish":
            # Files cannot prove a video went live; only a saved URL does.
            auto = "done" if signals["publish"] else "todo"
        elif s == "packaging":
            # Packaging often comes first on this channel, so it is judged alone.
            auto = "done" if signals["packaging"] or signals["publish"] \
                else "active" if has else "todo"
        elif s == "shorts":
            # Shorts come after the video is live; only you can call them finished.
            auto = "active" if has else "todo"
        else:
            auto = "done" if signals.get(s) or later_evidence or signals["publish"] \
                else "active" if has else "todo"
        status = overrides.get(s) if overrides.get(s) in STATUSES else auto
        if s not in overrides and not has and (marks or {}).get(s) == "skipped":
            status = "skipped"                    # found not required: crossed out, not in the way
        stages.append({
            "id": s, "label": STAGE_LABELS[s], "status": status, "auto": auto,
            "manual": s in overrides, "files": e["files"],
            "first": int(e["first"]) or None, "last": int(e["last"]) or None,
            "evidence": e["items"],
        })
        if s != "packaging":      # thumbnails existing says nothing about the edit
            later_evidence = later_evidence or has
    stages.reverse()

    current = next((s["id"] for s in stages if s["status"] not in ("done", "skipped")), "done")
    last_activity = max([s["last"] or 0 for s in stages] + [0])
    if not last_activity:
        try:
            last_activity = int(folder.stat().st_mtime)
        except OSError:
            last_activity = 0
    idle_days = int((time.time() - last_activity) / 86400) if last_activity else None

    # What the rules say, wherever the folder sits: finished, or untouched for a month.
    should_archive = current == "done" or (idle_days is not None and idle_days > ARCHIVE_AFTER_DAYS)
    if where == "archive":      # sorted layout: the folder's place is the answer
        archived = True
    elif where == "open":
        archived = bool(st.get("archived"))
    else:
        archived = st.get("archived")
        if archived is None:
            archived = should_archive
        if st.get("pinned"):
            archived = False

    return {
        "id": folder.name, "title": st.get("title") or title,
        # Set by hand; a folder named "(sponsored)" is labelled so by itself.
        "label": st.get("label") or auto_label(title, label_rows if label_rows is not None else DEFAULT_LABELS),
        "label_manual": bool(st.get("label")),
        "start": start.isoformat(), "sponsored": "sponsor" in folder.name.lower(),
        "stages": stages, "current": current,
        "last_activity": last_activity or None, "idle_days": idle_days,
        "archived": bool(archived), "archived_manual": st.get("archived") is not None,
        "where": where, "should_archive": bool(should_archive) and where == "open",
        "pinned": bool(st.get("pinned")),
        "deadline": st.get("deadline") or "", "note": st.get("note") or "",
        "publish_url": publish_url,
        "published": ({"id": video["id"], "title": video["title"],
                       "date": video.get("published", ""), "views": video.get("views")}
                      if video and not st.get("publish_url") else None),
        # Why this upload (or none) is on the job, and what else it could be.
        "match": {
            "reason": "url" if st.get("publish_url") else (match or {}).get("reason", "") if video or (match or {}).get("reason") in ("unlinked", "ambiguous") else "",
            "why": "The published URL was saved by hand." if st.get("publish_url") else (match or {}).get("why", ""),
            "pin": st.get("publish_pin") or ("none" if st.get("publish_match") is False else ""),
            "candidates": (match or {}).get("candidates", []),
        },
        "script": script, "final_export": final_export,
        "thumbnails": thumbs, "thumbnail": st.get("thumbnail") or (thumbs[0] if thumbs else ""),
        # Once live, the cover is the thumbnail YouTube actually shows.
        "youtube_thumbnail": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg" if vid else "",
        "top_files": top_files[:60],
    }


def _fresh(yt: Path) -> bool:
    return bool(_cache["jobs"] and _cache["root"] == str(yt)
                and time.time() - _cache["ts"] < _CACHE_TTL)


def list_jobs(root: Path, *, force: bool = False) -> dict:
    """Every job on the NAS, newest first, with the folder-level health of the scan."""
    yt = youtube_root()
    if not force and _fresh(yt):
        jobs = _cache["jobs"]
    else:
        # One scan at a time: callers that waited reuse the result instead of scanning again.
        with _SCAN_LOCK:
            if not force and _fresh(yt):
                jobs = _cache["jobs"]
            else:
                jobs = _scan(root, yt)
    return {"root": str(yt), "mounted": yt.is_dir(), "stages": [
        {"id": s, "label": STAGE_LABELS[s]} for s in STAGES], "jobs": jobs,
        "scanned": int(_cache["ts"]), "labels": labels(root),
        "uploads_synced": load_uploads(root)["ts"]}


def _scan(root: Path, yt: Path) -> list[dict]:
    now = time.time()
    jobs: list[dict] = []
    if yt.is_dir():
        state = load_state(root)
        dirs = job_dirs(yt)
        from core import studio                   # here, not at import: studio builds on jobs
        marks = studio.stage_marks(root)
        label_rows = labels(root)
        names = sorted(dirs, reverse=True)
        report = _match_report(root, dirs, state)
        _cache["matches"] = report
        _cache["matches_stale"] = False
        _cache["dirs"] = dirs
        for name in names:
            job = scan_job(dirs[name][0], state, (report.get(name) or {}).get("video"), dirs[name][1],
                           label_rows, marks.get(name), report.get(name))
            if job:
                jobs.append(job)
    _cache.update(ts=now, root=str(yt), jobs=jobs)
    return jobs


def get_job(root: Path, job_id: str) -> dict | None:
    folder = job_folder(job_id)
    if not folder:
        return None
    if "matches" not in _cache or _cache["root"] != str(youtube_root()):
        list_jobs(root, force=True)
    state = load_state(root)
    if _cache.get("matches_stale"):      # uploads or a pin changed: re-pair, without rescanning the folders
        _cache["matches"] = _match_report(root, _cache.get("dirs") or {}, state)
        _cache["matches_stale"] = False
    where = (_cache.get("dirs") or {}).get(job_id, (None, "flat"))[1]
    from core import studio
    match = (_cache.get("matches") or {}).get(job_id)
    return scan_job(folder, state, (match or {}).get("video"), where, labels(root),
                    studio.stage_marks(root).get(job_id), match)


def job_folder(job_id: str) -> Path | None:
    """The folder for a job id, or None. The id must be a plain folder name."""
    if not job_id or "/" in job_id or "\\" in job_id or job_id in (".", "..") \
            or not _JOB_RE.match(job_id):
        return None
    hit = (_cache.get("dirs") or {}).get(job_id) if _cache.get("root") == str(youtube_root()) else None
    if hit and hit[0].is_dir():
        return hit[0]
    hit = job_dirs(youtube_root()).get(job_id)       # not scanned yet, or it was just moved
    return hit[0] if hit else None


def resolve_file(job_id: str, rel: str) -> Path | None:
    """A file inside a job folder, refusing anything that escapes it."""
    folder = job_folder(job_id)
    if not folder or not rel:
        return None
    target = Path(os.path.realpath(folder / rel))
    base = os.path.realpath(folder)
    if not str(target).startswith(base + os.sep) or not target.is_file():
        return None
    return target


def file_kind(path: Path) -> str:
    ext = path.suffix.lower()
    return "image" if ext in _IMAGE_EXT else "text" if ext in _TEXT_EXT \
        else "video" if ext in _VIDEO_EXT else "pdf" if ext == ".pdf" else "other"


def list_folder(job_id: str, rel: str = "") -> list[dict] | None:
    """One level of a job folder, for the detail drawer."""
    folder = job_folder(job_id)
    if not folder:
        return None
    target = Path(os.path.realpath(folder / rel)) if rel else folder
    base = os.path.realpath(folder)
    if str(target) != base and not str(target).startswith(base + os.sep):
        return None
    out = []
    try:
        for e in sorted(os.scandir(target), key=lambda e: (not e.is_dir(), e.name.lower())):
            if e.name.startswith("."):
                continue
            is_dir = e.is_dir(follow_symlinks=False)
            st = e.stat()
            out.append({"name": e.name, "rel": os.path.relpath(e.path, base), "dir": is_dir,
                        "size": 0 if is_dir else st.st_size, "mtime": int(st.st_mtime),
                        "kind": "dir" if is_dir else file_kind(Path(e.name))})
    except OSError:
        return None
    return out[:400]


_ALLOWED_FIELDS = {"archived", "pinned", "deadline", "note", "publish_url", "title", "thumbnail",
                   "publish_match", "publish_pin", "label"}
_MATCH_FIELDS = {"publish_url", "publish_match", "publish_pin"}


def _pin_value(val) -> str:
    """A pin as stored: an 11-character video id, "none", or "" to clear it."""
    val = str(val or "").strip()
    if not val or val.lower() == "auto":
        return ""
    if val.lower() == "none":
        return "none"
    vid = _video_id(val) or (val if re.fullmatch(r"[A-Za-z0-9_-]{11}", val) else "")
    if not vid:
        raise ValueError("publish_pin must be a YouTube video id or URL, 'none', or empty")
    return vid


def update_job(root: Path, job_id: str, changes: dict) -> dict:
    """Apply manual facts to a job: stage overrides, archive, deadline, note, URL.

    ``changes["stages"]`` maps a stage id to todo/active/done, or to "auto" to drop
    the override and go back to what the files say. ``archived`` accepts None to
    return to automatic archiving.
    """
    if not job_folder(job_id):
        raise KeyError(f"no job folder named {job_id!r}")
    state = load_state(root)
    st = dict(state.get(job_id) or {})
    for key, val in changes.items():
        if key == "stages":
            cur = dict(st.get("stages") or {})
            for sid, status in (val or {}).items():
                if sid not in STAGES:
                    raise ValueError(f"unknown stage {sid!r}")
                if status in (None, "", "auto"):
                    cur.pop(sid, None)
                elif status in STATUSES:
                    cur[sid] = status
                else:
                    raise ValueError(f"unknown status {status!r}")
            st["stages"] = cur
        elif key in _ALLOWED_FIELDS:
            if key == "label" and val and val not in {x["id"] for x in labels(root)}:
                raise ValueError(f"unknown label {val!r}")
            if key == "deadline" and val:
                datetime.strptime(str(val), "%Y-%m-%d")      # raises ValueError if malformed
            if key == "publish_pin":
                val = _pin_value(val)
                if val:
                    st.pop("publish_match", None)      # the pin is the newer word
                    for other, o in state.items():     # one upload, one job
                        if other != job_id and val != "none" and isinstance(o, dict) \
                                and o.get("publish_pin") == val:
                            o.pop("publish_pin", None)
            if key in _MATCH_FIELDS:
                _cache["matches_stale"] = True
            if val is None or val == "":
                st.pop(key, None)
            else:
                st[key] = val
        else:
            raise ValueError(f"unknown field {key!r}")
    st["updated"] = int(time.time())
    state[job_id] = st
    write_json(_state_path(root), state)
    _cache["ts"] = 0.0
    return get_job(root, job_id) or {}


def log_activity(root: Path, text: str, job_id: str = "", who: str = "") -> dict:
    """Record one finished piece of work. Feeds the board and the morning page."""
    rows = read_json(_activity_path(root), [])
    rows = rows if isinstance(rows, list) else []
    row = {"ts": int(time.time()), "job": job_id or "", "who": (who or "")[:60],
           "text": (text or "").strip()[:500]}
    rows.append(row)
    write_json(_activity_path(root), rows[-2000:])
    return row


def recent_activity(root: Path, job_id: str = "", limit: int = 50) -> list[dict]:
    rows = read_json(_activity_path(root), [])
    rows = rows if isinstance(rows, list) else []
    if job_id:
        rows = [r for r in rows if r.get("job") == job_id]
    return list(reversed(rows[-limit:]))


# ── documents inside a video folder, and new video folders ───────────────────
_DOC_DIRS = ("", "research", "upload", "shorts", "edit")
_DOC_EXT = (".md", ".txt", ".json", ".srt")


def inherit(path: Path) -> None:
    """Give a new file or folder the owner and access of the folder it sits in.

    Plutus usually runs as root in its container; without this, what it creates
    on a shared drive belongs to root and the people using the share cannot
    edit or move it.
    """
    try:
        st = path.parent.stat()
        os.chown(path, st.st_uid, st.st_gid)
        os.chmod(path, st.st_mode & (0o7777 if path.is_dir() else 0o666))
    except OSError:
        pass                                    # not the owner and not root: leave it as created


def create_job(title: str, idea: str = "") -> str:
    """Make the folder for a new video and write the idea into it. Returns the job id."""
    clean = re.sub(r"[\\/:*?\"<>|\r\n]+", " ", title).strip(" .")[:70]
    if not clean:
        raise ValueError("a title is required")
    yt = youtube_root()
    parent = yt / OPEN_DIR if (yt / OPEN_DIR).is_dir() else yt
    name = f"{date.today():%Y%m%d}_{clean}"
    if name in job_dirs(yt):
        raise FileExistsError(f"a video folder named {name} already exists")
    folder = parent / name
    try:
        folder.mkdir()
        inherit(folder)
        if idea.strip():
            (folder / "IDEA.md").write_text(f"# {clean}\n\n{idea.strip()}\n", encoding="utf-8")
            inherit(folder / "IDEA.md")
    except OSError as e:
        raise PermissionError(f"could not create the video folder: {e.strerror or e}") from e
    _cache["ts"] = 0.0
    return name


def _doc_path(job_id: str, rel: str) -> Path:
    folder = job_folder(job_id)
    if not folder:
        raise KeyError(f"no video folder named {job_id!r}")
    rel = rel.strip().replace("\\", "/").lstrip("/")
    parts = rel.split("/")
    if len(parts) > 2 or (len(parts) == 2 and parts[0] not in _DOC_DIRS) or ".." in parts \
            or Path(rel).suffix.lower() not in _DOC_EXT or not parts[-1]:
        raise ValueError("a document is a .md/.txt/.json/.srt file in the video folder or in its "
                         "research, upload, shorts or edit folder")
    return folder / rel


def read_doc(job_id: str, rel: str, limit: int = 200_000) -> str:
    path = _doc_path(job_id, rel)
    if not path.is_file():
        raise FileNotFoundError(f"{rel} does not exist in {job_id}")
    return path.read_text(encoding="utf-8", errors="replace")[:limit]


def write_doc(job_id: str, rel: str, text: str) -> dict:
    """Write a document into a video folder. An existing file is never
    overwritten: it moves to ``_old`` with a timestamp first."""
    path = _doc_path(job_id, rel)
    kept = ""
    try:
        if not path.parent.is_dir():
            path.parent.mkdir(parents=True)
            inherit(path.parent)
        if path.is_file():
            old_dir = path.parent / "_old"
            if not old_dir.is_dir():
                old_dir.mkdir()
                inherit(old_dir)
            kept_path = old_dir / f"{path.stem}_old_{time.strftime('%Y%m%d_%H%M%S')}{path.suffix}"
            path.rename(kept_path)
            kept = str(kept_path.relative_to(job_folder(job_id)))
        path.write_text(text, encoding="utf-8")
        inherit(path)
    except OSError as e:
        raise PermissionError(f"could not write {rel}: {e.strerror or e}") from e
    _cache["ts"] = 0.0
    return {"written": rel, "previous_kept_as": kept, "bytes": len(text.encode("utf-8"))}


def append_doc(job_id: str, rel: str, text: str) -> dict:
    """Add to the end of a document (a log), creating it when it is not there."""
    path = _doc_path(job_id, rel)
    try:
        if not path.parent.is_dir():
            path.parent.mkdir(parents=True)
            inherit(path.parent)
        new = not path.is_file()
        with path.open("a", encoding="utf-8") as fh:
            fh.write(text if text.endswith("\n") else text + "\n")
        if new:
            inherit(path)
    except OSError as e:
        raise PermissionError(f"could not write {rel}: {e.strerror or e}") from e
    return {"written": rel, "bytes": path.stat().st_size}


SCRIPT_EXT = (".md", ".markdown", ".txt", ".docx", ".pdf")
_SCRIPT_FIRST = (re.compile(r"teleprompt|read.?off|film", re.I), re.compile(r"script", re.I))
_NOT_A_SCRIPT = re.compile(r"^(idea|readme|notes?|todo|edit log|upload pack)\b", re.I)


def script_files(job_id: str) -> list[dict]:
    """Everything in a video's folder that could be read from while filming, likeliest first."""
    folder = job_folder(job_id)
    if not folder:
        raise KeyError(f"no video folder named {job_id!r}")
    rows = []
    for p in folder.iterdir():
        if p.is_file() and p.suffix.lower() in SCRIPT_EXT and _visible(p.name):
            rank = next((i for i, pat in enumerate(_SCRIPT_FIRST) if pat.search(p.name)), 2 + bool(_NOT_A_SCRIPT.match(p.name)))
            rows.append((rank, -p.stat().st_mtime, {"name": p.name, "likely": rank < 2}))
    return [r for _, _, r in sorted(rows, key=lambda x: x[:2])]


def script_path(job_id: str, name: str) -> Path:
    """A script file directly in a video's folder (no sub-folders, no climbing out)."""
    folder = job_folder(job_id)
    if not folder:
        raise KeyError(f"no video folder named {job_id!r}")
    if "/" in name or "\\" in name or name.startswith(".") or Path(name).suffix.lower() not in SCRIPT_EXT:
        raise ValueError("not a script file")
    path = folder / name
    if not path.is_file():
        raise FileNotFoundError(f"{name} is not in {job_id}")
    return path


def library_path(rel: str = "") -> Path:
    """A path inside the shared library (00_Library), refusing anything outside it."""
    base = (youtube_root() / "00_Library").resolve()
    target = (base / rel.strip().lstrip("/")).resolve()
    if target != base and base not in target.parents:
        raise ValueError("outside the library")
    return target


def library_note(name: str, text: str) -> dict:
    """Add a dated entry to one of the agents' own notebooks in the library (``Agents/<name>.md``).
    Only there, only appended: the library's other files are the owner's and stay read-only."""
    clean = re.sub(r"[^\w .()-]+", "", name).strip()[:60]
    if not clean:
        raise ValueError("a notebook name is required")
    path = library_path(f"Agents/{clean}.md")
    try:
        if not path.parent.is_dir():
            path.parent.mkdir(parents=True)
            inherit(path.parent)
        new = not path.is_file()
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"\n## {time.strftime('%Y-%m-%d')}\n{text.strip()}\n")
        if new:
            inherit(path)
    except OSError as e:
        raise PermissionError(f"could not write the notebook: {e.strerror or e}") from e
    return {"written": f"Agents/{clean}.md", "bytes": path.stat().st_size}


def library_list(rel: str = "") -> list[dict]:
    target = library_path(rel)
    if not target.is_dir():
        raise FileNotFoundError(f"no library folder {rel!r}")
    base = library_path()
    out = []
    for e in sorted(os.scandir(target), key=lambda e: (not e.is_dir(), e.name.lower())):
        if e.name.startswith("."):
            continue
        out.append({"name": e.name, "rel": str(Path(e.path).relative_to(base)), "dir": e.is_dir(),
                    "size": 0 if e.is_dir() else e.stat().st_size})
    return out[:300]


def library_read(rel: str, limit: int = 120_000) -> str:
    target = library_path(rel)
    if not target.is_file() or target.suffix.lower() not in _TEXT_EXT:
        raise FileNotFoundError(f"{rel} is not a text file in the library")
    return target.read_text(encoding="utf-8", errors="replace")[:limit]
