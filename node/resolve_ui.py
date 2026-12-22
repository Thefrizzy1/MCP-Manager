#!/usr/bin/env python3
"""resolve_ui.py — DaVinci Resolve's own menus and keyboard shortcuts, as tools for the editor (macOS).

Scripting does not reach everything in DaVinci: a lot is only a menu entry or a shortcut. This small
MCP server (it talks over stdin and stdout) lets the editor's session press those, and only those:
it lists a menu, clicks an entry by its path, or sends a shortcut, always to DaVinci Resolve and to
nothing else on the computer. It needs Accessibility for the program that starts it.

Standard library only.
"""
from __future__ import annotations

import json
import subprocess
import sys

import os

APP = os.environ.get("RESOLVE_UI_APP", "Resolve")       # the process name of DaVinci Resolve (another one only for testing)
KEYS = {"space": 49, "return": 36, "enter": 36, "tab": 48, "escape": 53, "esc": 53, "delete": 51, "backspace": 51,
        "forwarddelete": 117, "left": 123, "right": 124, "down": 125, "up": 126, "home": 115, "end": 119,
        "pageup": 116, "pagedown": 121, "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98,
        "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111}
MODS = {"cmd": "command down", "command": "command down", "shift": "shift down", "alt": "option down",
        "option": "option down", "opt": "option down", "ctrl": "control down", "control": "control down"}

LIST = '''on run argv
  tell application "System Events" to tell process "%s"
    set target to menu 1 of menu bar item (item 1 of argv) of menu bar 1
    repeat with k from 2 to (count of argv)
      set target to menu 1 of (first menu item of target whose name is (item k of argv))
    end repeat
    set out to ""
    repeat with entry in (every menu item of target)
      set label to name of entry
      if label is not missing value then
        set mark to ""
        if (count of menus of entry) > 0 then set mark to " >"
        if not (enabled of entry) then set mark to mark & " (greyed out)"
        set out to out & label & mark & linefeed
      end if
    end repeat
    return out
  end tell
end run''' % APP

TOP = '''tell application "System Events" to tell process "%s" to return name of every menu bar item of menu bar 1''' % APP

CLICK = '''on run argv
  tell application "System Events" to tell process "%s"
    set frontmost to true
    set target to menu bar item (item 1 of argv) of menu bar 1
    set target to menu 1 of target
    repeat with k from 2 to (count of argv)
      set entry to (first menu item of target whose name is (item k of argv))
      if k is (count of argv) then
        if not (enabled of entry) then return "greyed out"
        click entry
        return "clicked"
      end if
      set target to menu 1 of entry
    end repeat
  end tell
end run''' % APP


def osa(script: str, *args: str) -> str:
    r = subprocess.run(["osascript", "-e", script, *args], capture_output=True, text=True, timeout=25)
    if r.returncode != 0:
        why = (r.stderr or "").strip()
        if "not allowed assistive access" in why or "-1719" in why or "-25211" in why:
            raise RuntimeError("macOS does not allow pressing DaVinci's buttons yet: allow Accessibility for Plutus in System Settings.")
        if "process" in why and "Resolve" in why and ("-1728" in why or "Can’t get" in why or "Can't get" in why):
            raise RuntimeError("DaVinci Resolve is not open, or that menu entry does not exist. List the menu first.")
        raise RuntimeError(why[-300:] or "DaVinci did not answer")
    return r.stdout.strip()


def menu_list(path: list[str]) -> str:
    if not path:
        return "Menus: " + osa(TOP)
    return osa(LIST, *path) or "(empty)"


def menu_click(path: list[str]) -> str:
    if len(path) < 2:
        raise RuntimeError("give the whole path: the menu, then the entry (and sub-entries), e.g. ['Timeline', 'Add Track']")
    got = osa(CLICK, *path)
    if got == "greyed out":
        raise RuntimeError(" > ".join(path) + " is greyed out right now (wrong page, or nothing selected).")
    return "Clicked " + " > ".join(path)


def key(combo: str) -> str:
    parts = [p.strip().lower() for p in combo.replace(" ", "").split("+") if p.strip()]
    if not parts:
        raise RuntimeError("give a shortcut, e.g. 'cmd+b' or 'shift+delete'")
    *mods, last = parts
    bad = [m for m in mods if m not in MODS]
    if bad:
        raise RuntimeError(f"unknown modifier {bad[0]!r}: use cmd, shift, alt, ctrl")
    using = (" using {" + ", ".join(MODS[m] for m in mods) + "}") if mods else ""
    if last in KEYS:
        press = f"key code {KEYS[last]}{using}"
    elif len(last) == 1 and last.isprintable() and last not in '"\\':
        press = f'keystroke "{last}"{using}'
    else:
        raise RuntimeError(f"unknown key {last!r}: one character, or one of {', '.join(sorted(KEYS))}")
    osa(f'tell application "System Events" to tell process "{APP}"\nset frontmost to true\n{press}\nend tell')
    return "Pressed " + combo


TOOLS = [
    {"name": "menu_list", "description": "List the entries of one of DaVinci Resolve's menus. Empty path = the names of the menus in the menu bar. "
     "An entry ending in ' >' has a sub-menu; '(greyed out)' cannot be clicked right now. Look before you click.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "array", "items": {"type": "string"},
                     "description": "Menu, then sub-menus, by their exact names, e.g. ['Timeline'] or ['Workspace', 'Scripts']"}}},
     "run": lambda a: menu_list([str(x) for x in a.get("path") or []])},
    {"name": "menu_click", "description": "Click one entry in DaVinci Resolve's menus, for what scripting cannot do. Give the full path by exact names. "
     "Say in the chat what you clicked. Never use it for Quit, Delete Project or anything that cannot be undone without the owner's yes.",
     "inputSchema": {"type": "object", "required": ["path"], "properties": {"path": {"type": "array", "items": {"type": "string"}, "minItems": 2,
                     "description": "e.g. ['Timeline', 'Detect Scene Cuts']"}}},
     "run": lambda a: menu_click([str(x) for x in a.get("path") or []])},
    {"name": "key", "description": "Send one keyboard shortcut to DaVinci Resolve, e.g. 'cmd+b' (blade), 'shift+delete' (ripple delete), 'space'. "
     "It acts on whatever is selected in DaVinci, so set the playhead and selection with the scripting tools first.",
     "inputSchema": {"type": "object", "required": ["combo"], "properties": {"combo": {"type": "string", "description": "Modifiers and one key joined by +"}}},
     "run": lambda a: key(str(a.get("combo") or ""))},
]


def handle(msg: dict) -> dict | None:
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": msg.get("params", {}).get("protocolVersion", "2025-03-26"),
                "capabilities": {"tools": {}}, "serverInfo": {"name": "resolve-ui", "version": "1"}}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": [{k: t[k] for k in ("name", "description", "inputSchema")} for t in TOOLS]}}
    if method == "tools/call":
        params = msg.get("params") or {}
        tool = next((t for t in TOOLS if t["name"] == params.get("name")), None)
        try:
            if not tool:
                raise RuntimeError("no such tool")
            text, bad = tool["run"](params.get("arguments") or {}), False
        except (RuntimeError, subprocess.TimeoutExpired, OSError) as e:
            text, bad = f"Error: {e}", True
        return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": bad}}
    if mid is not None and method not in (None, "ping"):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "not supported"}}
    return {"jsonrpc": "2.0", "id": mid, "result": {}} if mid is not None else None


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            out = handle(json.loads(line))
        except ValueError:
            continue
        if out is not None:
            sys.stdout.write(json.dumps(out) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
