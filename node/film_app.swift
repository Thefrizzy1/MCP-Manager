// Plutus in the menu bar: this Mac's node and film station. A click on the icon opens a small window with the
// camera, the microphone, DaVinci and the record button; the same things show on the Film page of the dashboard.
import AppKit
import WebKit

final class App: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let popover = NSPopover()
    let web = WKWebView(), station = Process(), pipe = Pipe()
    let home = URL(string: "http://localhost:8798/")!
    var tries = 0, loaded = false

    func applicationDidFinishLaunching(_: Notification) {
        let res = Bundle.main.resourceURL!, bin = Bundle.main.bundleURL.appendingPathComponent("Contents/MacOS")
        station.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        // The scripts are run from Application Support when they are there, so they can be brought up to date
        // without building the app again (a new build makes macOS forget every permission it was given).
        let live = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PlutusNode/app")
        let scripts = FileManager.default.fileExists(atPath: live.appendingPathComponent("film_station.py").path) ? live : res
        station.arguments = [scripts.appendingPathComponent("film_station.py").path, "--app", "--node"]
        var env = ProcessInfo.processInfo.environment
        for name in ["film_mic", "film_eos", "film_cam", "film_words"] { env[name.uppercased()] = bin.appendingPathComponent(name).path }
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        station.environment = env
        station.standardInput = pipe
        let logs = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/plutus-node.log")
        FileManager.default.createFile(atPath: logs.path, contents: nil)
        if let out = try? FileHandle(forWritingTo: logs) { out.seekToEndOfFile(); station.standardOutput = out; station.standardError = out }
        do { try station.run() } catch { say("Plutus could not start.", error.localizedDescription) }

        web.navigationDelegate = self
        web.uiDelegate = self
        web.setValue(false, forKey: "drawsBackground")
        let page = NSViewController()
        page.view = web
        popover.contentViewController = page
        popover.contentSize = NSSize(width: 400, height: 660)
        popover.behavior = .transient
        if let b = item.button {
            b.image = NSImage(systemSymbolName: "video.circle.fill", accessibilityDescription: "Plutus")
            b.target = self
            b.action = #selector(click)
            b.sendAction(on: [.leftMouseUp, .rightMouseUp])
        }
        web.load(URLRequest(url: home))
    }

    @objc func click() {
        if NSApp.currentEvent?.type == .rightMouseUp { return menu() }
        if popover.isShown { return popover.performClose(nil) }
        guard let b = item.button else { return }
        if !loaded { web.load(URLRequest(url: home)) }
        NSApp.activate(ignoringOtherApps: true)
        popover.show(relativeTo: b.bounds, of: b, preferredEdge: .minY)
        popover.contentViewController?.view.window?.makeKey()
    }

    func menu() {
        let m = NSMenu()
        m.addItem(withTitle: "Open the dashboard", action: #selector(dashboard), keyEquivalent: "").target = self
        m.addItem(withTitle: "Show the log", action: #selector(log), keyEquivalent: "").target = self
        m.addItem(.separator())
        m.addItem(withTitle: "Quit Plutus", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        item.menu = m
        item.button?.performClick(nil)
        item.menu = nil
    }

    @objc func dashboard() {
        web.evaluateJavaScript("window.DASHBOARD || ''") { v, _ in
            if let s = v as? String, let u = URL(string: s) { NSWorkspace.shared.open(u) }
        }
    }

    @objc func log() {
        NSWorkspace.shared.open(FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/plutus-node.log"))
    }

    func say(_ title: String, _ text: String) {
        let a = NSAlert()
        a.messageText = title
        a.informativeText = text
        a.runModal()
    }

    func webView(_: WKWebView, didFinish _: WKNavigation!) { loaded = true }

    func webView(_: WKWebView, didFailProvisionalNavigation _: WKNavigation!, withError error: Error) {
        tries += 1
        if tries > 120 { return }       // the station is not up; a click on the icon tries again
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { self.web.load(URLRequest(url: self.home)) }
    }

    // A web view shows no file chooser by itself.
    func webView(_: WKWebView, runOpenPanelWith p: WKOpenPanelParameters, initiatedByFrame _: WKFrameInfo,
                 completionHandler done: @escaping @MainActor @Sendable ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.begin { done($0 == .OK ? panel.urls : nil) }
    }

    func applicationShouldTerminate(_: NSApplication) -> NSApplication.TerminateReply {
        guard station.isRunning else { return .terminateNow }
        try? pipe.fileHandleForWriting.close()      // the station closes the sound file, then ends
        DispatchQueue.global().async {
            self.station.waitUntilExit()
            DispatchQueue.main.async { NSApp.reply(toApplicationShouldTerminate: true) }
        }
        return .terminateLater
    }
}

func menu() -> NSMenu {
    // Not shown (the app lives in the menu bar), but without it pasting a password does not work.
    let bar = NSMenu(), top = NSMenuItem(), sub = NSMenu(title: "Edit")
    for (title, action, key) in [("Cut", #selector(NSText.cut(_:)), "x"), ("Copy", #selector(NSText.copy(_:)), "c"),
                                 ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a")] {
        sub.addItem(withTitle: title, action: action, keyEquivalent: key)
    }
    top.submenu = sub
    bar.addItem(top)
    return bar
}

let app = NSApplication.shared, delegate = App()
app.setActivationPolicy(.accessory)
app.delegate = delegate
app.mainMenu = menu()
app.run()
