# Plutus node

The small program that turns a machine into a worker's hands. It reports the
machine to the Overview page, asks the Plutus server for work, does it and
reports back. Outgoing connections only; standard-library Python 3.9+.

## What a node can do

| Kind | What happens |
|---|---|
| `wake` | Sends a wake-on-LAN packet to another machine on the same network. Run this on a machine that is always on, on the host itself (not in a bridged container). |
| `comfy_test` | Starts ComfyUI if needed, fetches missing models, runs the given prompts with the standard inputs, measures seconds and peak VRAM, and removes the models it fetched. |

It powers the machine off only when all of this is true: the server woke it,
its queue is empty, the machine's work hours allow power-off, and nobody has
touched mouse or keyboard for `idle_minutes`.

## Set up

1. Copy `plutus_node.py` and a `node.json` next to it:

   ```json
   {
     "plutus_mcp": "http://YOUR-PLUTUS-HOST:8765/mcp",
     "machine": "windows-pc",
     "kinds": ["comfy_test"],
     "comfy_dir": "C:/path/to/ComfyUI",
     "inputs_dir": "//NAS/share/Lab Inputs"
   }
   ```

2. Try it: `python plutus_node.py once` prints `idle`, `job` or `poweroff` and the machine appears on the Overview.
3. Run it at boot.
   - **Windows:** `install_windows.ps1` registers a scheduled task that starts it at boot, whether or not anyone is logged in.
   - **Linux:** copy `plutus-node.service` to `/etc/systemd/system/`, then `systemctl enable --now plutus-node`.
4. On the Overview, click the machine and set its work hours.

Wake-on-LAN also needs the machine itself to allow it: enabled in the BIOS and
on the network adapter, and on Windows with Fast Startup switched off.

## Teleprompter tablet on USB (macOS)

`tablet_usb.py` opens the teleprompter on an Android tablet whenever it is plugged in, keeps its screen on
while the cable is in, and shows the tablet in a window the Mac's mouse and keyboard can control.

1. `brew install scrcpy` and `brew install --cask android-platform-tools`
2. On the tablet: Settings, About tablet, Software information, tap *Build number* seven times; then
   Settings, Developer options, *USB debugging* on. Plug it in and allow this computer.
3. `python3 node/tablet_usb.py --plutus HOST:8766 --install` (undo with `--remove`)

## The Senior Editor on this computer

On a computer with DaVinci Resolve the node also hosts the Senior Editor. Every few seconds it tells the server
whether DaVinci is installed, open and reachable (the in-app bridge under Workspace > Scripts > resolve_bridge, or
Studio's own scripting), and when the editor was dropped on this computer in the Overview it runs each of its turns
as a Claude session here, with the DaVinci MCP server and a few Plutus tools.

- Needs a signed-in Claude CLI on the computer (`claude`, then `/login`, once) and the DaVinci MCP server. Both are
  found by themselves where Claude Code already has them; otherwise set `claude_bin` and `resolve_mcp`
  (`{"command": ..., "args": [...], "env": {...}}`) in `node.json`.
- `videos_dir` is where the open video folders are on this computer (the mounted share), so media can be imported.
- It opens DaVinci when a turn waits, and on macOS tries to switch the bridge on through DaVinci's menu.
- Each video's memory is `edit/EDIT LOG.md` in its folder, so a later session, on any computer, carries on from it.

## Plutus in the menu bar (macOS app)

`node/build_film_app.sh` builds *Plutus.app*: this Mac's node and the film station in one, behind an icon in the menu
bar. A click shows the camera, the microphone with its level, DaVinci's state and the record button; the same shows
on the Film page of the dashboard, where Record, the microphone and the folder can be set too. With `--login` as second
argument (`node/build_film_app.sh ~/Applications --login`) it starts at login and takes over from the background node.

One Record button for a filming session: it records the microphone (uncompressed, 24-bit), starts the camera
through Canon's EOS Utility when that is open, and starts the teleprompter. Afterwards it finds the camera's clip,
lines it up with the microphone **by sound** (the camera's clock does not matter), puts one `.mov` in the video's
`recordings` folder (the camera's picture untouched, the microphone as first sound track, the camera's own sound as
second) and writes what was said next to it as `.srt` and `.txt`, on this Mac (macOS 26 or newer).

The camera's picture comes from Canon's EOS Webcam Utility service when that offers the camera as a video device,
otherwise from EOS Utility's live view.

1. `brew install ffmpeg`, then `node/build_film_app.sh`.
2. Once: `python3 node/film_station.py --videos "/Volumes/SHARE/Videos" --plutus HOST:8766 --links`. It remembers both
   and prints the addresses for Stream Deck's *Website* button (tick *GET request in background*).
3. Allow the microphone, the camera, Accessibility (it presses EOS Utility's buttons) and Screen Recording (it shows
   EOS Utility's live view, nothing else). macOS asks again after a rebuild.
4. Sign in to Plutus in the window, for the teleprompter and the Film page; the login goes into the keychain.

Clips are taken from the folder EOS Utility downloads to, or from a memory card in a reader. Originals are never changed or
deleted. The working copies stay in `~/Movies/Film Station`. *Voice only* delivers the sound of a take that has no clip.
Recording needs a memory card in the camera.
