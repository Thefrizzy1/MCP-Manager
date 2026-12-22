#!/bin/sh
# Builds "Plutus.app" (the menu bar node and film station) into the folder given (default ~/Applications).
# Needs Apple's command line tools and ffmpeg. `build_film_app.sh --scripts` only updates the Python and page
# files the app runs and restarts it. With --login as second argument it also starts at login and replaces
# the old background node (com.plutus.node), so only one node runs on this Mac.
set -e
here="$(cd "$(dirname "$0")" && pwd)"
# The scripts the app runs. Kept outside the app too, so "--scripts" brings them up to date without a new
# build: macOS forgets the app's permissions on every build.
live="$HOME/Library/Application Support/PlutusNode/app"
mkdir -p "$live"
cp "$here/film_station.py" "$here/film_sync.py" "$here/film_station.html" "$here/plutus_node.py" "$here/resolve_ui.py" "$live/"
# Helpers the scripts start by themselves live next to them, so a new one needs no new build of the app either.
swiftc -O "$here/film_fetch.swift" -o "$live/film_fetch" 2>/dev/null
swiftc -O "$here/film_eos.swift" -o "$live/film_eos" 2>/dev/null
if [ "$1" = "--streamdeck" ]; then
  # The Stream Deck keys: copy the plugin in, give it this station's key, and start Stream Deck again so it loads.
  plugins="$HOME/Library/Application Support/com.elgato.StreamDeck/Plugins"
  [ -d "$plugins" ] || { echo "Stream Deck is not installed for this user."; exit 1; }
  rm -rf "$plugins/com.plutus.film.sdPlugin"
  cp -R "$here/streamdeck/com.plutus.film.sdPlugin" "$plugins/"
  /usr/bin/python3 - "$plugins/com.plutus.film.sdPlugin/key.js" <<'KEY'
import json, sys
from pathlib import Path
key = json.loads((Path.home() / "Library/Application Support/PlutusFilm/settings.json").read_text())["key"]
Path(sys.argv[1]).write_text("window.PLUTUS_KEY = " + json.dumps(key) + ";\n")
KEY
  chmod 600 "$plugins/com.plutus.film.sdPlugin/key.js"
  osascript -e 'quit app "Elgato Stream Deck"' >/dev/null 2>&1 || true
  sleep 3
  open -g -a "Elgato Stream Deck"
  echo "Stream Deck: the Plutus Film keys are installed. They are in the action list on the right, under Plutus Film."
  exit 0
fi
if [ "$1" = "--scripts" ]; then
  osascript -e 'quit app id "com.plutus.film"' >/dev/null 2>&1 || true
  sleep 2
  open -g "$HOME/Applications/Plutus.app"
  echo "Scripts updated; Plutus restarted. Permissions are untouched."
  exit 0
fi
app="${1:-$HOME/Applications}/Plutus.app"
old="${1:-$HOME/Applications}/Film Station.app"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
new="$tmp/Plutus.app/Contents"
mkdir -p "$new/MacOS" "$new/Resources" "$tmp/icon.iconset"
swiftc -O "$here/film_app.swift" -o "$new/MacOS/Plutus"
swiftc -O "$here/film_mic.swift" -o "$new/MacOS/film_mic"
swiftc -O "$here/film_eos.swift" -o "$new/MacOS/film_eos"
swiftc -O "$here/film_cam.swift" -o "$new/MacOS/film_cam"
swiftc -O "$here/film_words.swift" -o "$new/MacOS/film_words"
cp "$here/film_station.py" "$here/film_sync.py" "$here/film_station.html" "$here/plutus_node.py" "$here/resolve_ui.py" "$new/Resources/"

cat > "$tmp/icon.swift" <<'SWIFT'
import AppKit
for (size, name) in [(16, "16x16"), (32, "16x16@2x"), (32, "32x32"), (64, "32x32@2x"), (128, "128x128"), (256, "128x128@2x"),
                     (256, "256x256"), (512, "256x256@2x"), (512, "512x512"), (1024, "512x512@2x")] {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size, bitsPerSample: 8, samplesPerPixel: 4,
                               hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let s = CGFloat(size)
    func circle(_ r: CGFloat) -> NSBezierPath { NSBezierPath(ovalIn: NSRect(x: s / 2 - r * s, y: s / 2 - r * s, width: 2 * r * s, height: 2 * r * s)) }
    NSColor(red: 0.09, green: 0.1, blue: 0.12, alpha: 1).setFill()
    NSBezierPath(roundedRect: NSRect(x: s * 0.1, y: s * 0.1, width: s * 0.8, height: s * 0.8), xRadius: s * 0.18, yRadius: s * 0.18).fill()
    NSColor(white: 0.92, alpha: 1).setStroke()
    let ring = circle(0.25); ring.lineWidth = s * 0.035; ring.stroke()
    NSColor(red: 0.9, green: 0.25, blue: 0.25, alpha: 1).setFill()
    circle(0.18).fill()
    try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: "\(CommandLine.arguments[1])/icon_\(name).png"))
}
SWIFT
swiftc "$tmp/icon.swift" -o "$tmp/icon" && "$tmp/icon" "$tmp/icon.iconset"
iconutil -c icns "$tmp/icon.iconset" -o "$new/Resources/icon.icns"

cat > "$new/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Plutus</string>
<key>CFBundleIdentifier</key><string>com.plutus.film</string>
<key>CFBundleExecutable</key><string>Plutus</string>
<key>LSUIElement</key><true/>
<key>CFBundleIconFile</key><string>icon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>CFBundleVersion</key><string>1</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSMicrophoneUsageDescription</key><string>Records your voice while you film.</string>
<key>NSCameraUsageDescription</key><string>Shows what the camera sees while you film.</string>
<key>NSSpeechRecognitionUsageDescription</key><string>Writes a transcript of each take, on this Mac.</string>
<key>NSRemovableVolumesUsageDescription</key><string>Copies new clips from the camera's memory card.</string>
<key>NSNetworkVolumesUsageDescription</key><string>Puts the finished video in its folder on your server.</string>
<key>NSDesktopFolderUsageDescription</key><string>Finds the clips EOS Utility downloaded.</string>
<key>NSLocalNetworkUsageDescription</key><string>Starts and pauses the teleprompter.</string>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
PLIST
codesign --force --deep -s - "$tmp/Plutus.app"
mkdir -p "$(dirname "$app")"
osascript -e 'quit app id "com.plutus.film"' >/dev/null 2>&1 || true
rm -rf "$app" "$old"
mv "$tmp/Plutus.app" "$app"
# macOS ties permissions to the exact build; stale ones look allowed but do not work, so it has to ask again.
for what in Microphone Camera Accessibility ScreenCapture; do tccutil reset $what com.plutus.film >/dev/null 2>&1 || true; done
echo "Built $app"
if [ "$2" = "--login" ]; then
  agents="$HOME/Library/LaunchAgents"
  # The app is the node now: the old background node would report this Mac a second time.
  launchctl bootout "gui/$(id -u)/com.plutus.node" >/dev/null 2>&1 || true
  [ -f "$agents/com.plutus.node.plist" ] && mv "$agents/com.plutus.node.plist" "$agents/com.plutus.node.plist.off"
  cat > "$agents/com.plutus.app.plist" <<AGENT
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.plutus.app</string>
  <key>ProgramArguments</key><array><string>/usr/bin/open</string><string>-g</string><string>$app</string></array>
  <key>RunAtLoad</key><true/>
</dict></plist>
AGENT
  launchctl bootout "gui/$(id -u)/com.plutus.app" >/dev/null 2>&1 || true
  launchctl bootstrap "gui/$(id -u)" "$agents/com.plutus.app.plist"
  echo "Plutus starts at login; the old background node is switched off (its file is kept as com.plutus.node.plist.off)."
fi
