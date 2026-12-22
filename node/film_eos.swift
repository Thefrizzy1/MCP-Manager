// Presses the record button of Canon's EOS Utility, which holds the camera. EOS Utility has no interface for other
// programs, so this goes through macOS Accessibility, which the user allows once.
// film_eos status | press | open | ask     Prints one line of JSON.
// film_eos view                     Writes the live view as JPEG pictures, each after its length (4 bytes, big-endian).
import AppKit
import CoreImage
import ScreenCaptureKit

func get(_ e: AXUIElement, _ name: String) -> CFTypeRef? {
    var v: CFTypeRef?
    return AXUIElementCopyAttributeValue(e, name as CFString, &v) == .success ? v : nil
}
func all(_ e: AXUIElement, _ depth: Int = 0) -> [AXUIElement] {
    let kids = (depth < 12 ? get(e, kAXChildrenAttribute) as? [AXUIElement] : nil) ?? []
    return [e] + kids.flatMap { all($0, depth + 1) }
}
func frame(_ e: AXUIElement) -> CGRect {
    var p = CGPoint.zero, s = CGSize.zero
    if let v = get(e, kAXPositionAttribute) { AXValueGetValue(v as! AXValue, .cgPoint, &p) }
    if let v = get(e, kAXSizeAttribute) { AXValueGetValue(v as! AXValue, .cgSize, &s) }
    return CGRect(origin: p, size: s)
}
func done(_ d: [String: Any]) -> Never {
    print(String(data: try! JSONSerialization.data(withJSONObject: d, options: .sortedKeys), encoding: .utf8)!)
    exit(0)
}

let canonID = "com.canon.EOS-Utility-3"

/// The picture without the grey around it and the buttons under it.
func picture(_ b: CVPixelBuffer) -> CGRect? {
    CVPixelBufferLockBaseAddress(b, .readOnly)
    defer { CVPixelBufferUnlockBaseAddress(b, .readOnly) }
    let w = CVPixelBufferGetWidth(b), h = CVPixelBufferGetHeight(b), row = CVPixelBufferGetBytesPerRow(b)
    guard let base = CVPixelBufferGetBaseAddress(b)?.assumingMemoryBound(to: UInt8.self) else { return nil }
    func differs(_ x: Int, _ y: Int, _ c: (Int, Int, Int)) -> Bool {
        let p = base + y * row + x * 4
        return abs(Int(p[0]) - c.0) + abs(Int(p[1]) - c.1) + abs(Int(p[2]) - c.2) > 18
    }
    // Grey of the viewer, taken just inside its top left corner.
    let gx = w * 2 / 100, gy = h * 8 / 100, g = base + gy * row + gx * 4
    let grey = (Int(g[0]), Int(g[1]), Int(g[2]))
    // The viewer ends where the column of grey along its top ends.
    var right = gx
    while right < w - 1, !differs(right, gy, grey) { right += 1 }
    var bottom = gy
    while bottom < h - 1, !differs(gx, bottom, grey) { bottom += 1 }
    guard right - gx > 100, bottom - gy > 100 else { return nil }
    func busyRow(_ y: Int) -> Bool { stride(from: gx, to: right, by: 4).filter { differs($0, y, grey) }.count * 4 > (right - gx) * 4 / 10 }
    func busyColumn(_ x: Int, _ a: Int, _ z: Int) -> Bool { stride(from: a, to: z, by: 4).filter { differs(x, $0, grey) }.count * 4 > (z - a) * 4 / 10 }
    guard let top = (gy..<bottom).first(where: busyRow) else { return nil }
    let low = (top..<bottom).first { !busyRow($0) && !busyRow(min($0 + 3, h - 1)) } ?? bottom
    guard let left = (gx..<right).first(where: { busyColumn($0, top, low) }),
          let end = (left..<right).reversed().first(where: { busyColumn($0, top, low) }), end - left > 100, low - top > 60 else { return nil }
    return CGRect(x: left, y: h - low, width: end - left + 1, height: low - top)     // Core Image counts from below
}

final class View: NSObject, SCStreamOutput, SCStreamDelegate {
    let ci = CIContext(), space = CGColorSpace(name: CGColorSpace.sRGB)!
    var crop: CGRect?, checked = Date.distantPast, stream: SCStream?
    func start() async {
        do {
            let all = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
            guard let w = all.windows.first(where: { $0.owningApplication?.bundleIdentifier == canonID && ($0.title ?? "").contains("Live View") })
            else { exit(3) }
            let c = SCStreamConfiguration()
            (c.width, c.height) = (Int(w.frame.width) * 2, Int(w.frame.height) * 2)
            c.minimumFrameInterval = CMTime(value: 1, timescale: 30)
            c.showsCursor = false
            c.pixelFormat = kCVPixelFormatType_32BGRA
            c.ignoreShadowsSingleWindow = true
            let s = SCStream(filter: SCContentFilter(desktopIndependentWindow: w), configuration: c, delegate: self)
            try s.addStreamOutput(self, type: .screen, sampleHandlerQueue: DispatchQueue(label: "view"))
            try await s.startCapture()
            stream = s
        } catch { exit(4) }
    }
    func stream(_: SCStream, didStopWithError _: Error) { exit(3) }
    func stream(_: SCStream, didOutputSampleBuffer b: CMSampleBuffer, of _: SCStreamOutputType) {
        guard let p = b.imageBuffer else { return }
        if Date().timeIntervalSince(checked) > 1 {
            checked = Date()
            // When the edges cannot be told apart (a dark scene, a changed window): the whole viewer.
            let w = CGFloat(CVPixelBufferGetWidth(p)), h = CGFloat(CVPixelBufferGetHeight(p))
            crop = picture(p) ?? crop ?? CGRect(x: w * 0.01, y: h * 0.11, width: w * 0.69, height: h * 0.84).integral
        }
        guard let crop else { return }
        let scale = min(1, 1280 / crop.width)
        let image = CIImage(cvPixelBuffer: p).cropped(to: crop).transformed(by: CGAffineTransform(translationX: -crop.minX, y: -crop.minY))
            .transformed(by: CGAffineTransform(scaleX: scale, y: scale))
        let quality = [CIImageRepresentationOption(rawValue: kCGImageDestinationLossyCompressionQuality as String): 0.75]
        guard let jpeg = ci.jpegRepresentation(of: image, colorSpace: space, options: quality) else { return }
        var size = UInt32(jpeg.count).bigEndian
        let all = Data(bytes: &size, count: 4) + jpeg
        all.withUnsafeBytes { if fwrite($0.baseAddress, 1, all.count, stdout) != all.count { exit(0) } }
        fflush(stdout)
    }
}

let what = CommandLine.arguments.dropFirst().first ?? "status"
if what == "view" {
    _ = CGMainDisplayID()       // connects this process to the window server
    if !CGPreflightScreenCaptureAccess() { exit(5) }
    let view = View()
    Task { await view.start() }
    DispatchQueue.global().async { while readLine() != nil {}; exit(0) }    // the station closed the pipe
    RunLoop.main.run()
}
if what == "ask view" { done(["state": CGRequestScreenCaptureAccess() ? "ready" : "not allowed"]) }
let allowed = AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": what == "ask"] as CFDictionary)
guard let canon = NSRunningApplication.runningApplications(withBundleIdentifier: canonID).first else {
    done(["state": "closed"])
}
if !allowed { done(["state": "not allowed"]) }
let app = AXUIElementCreateApplication(canon.processIdentifier)
AXUIElementSetMessagingTimeout(app, 3)
let windows = get(app, kAXWindowsAttribute) as? [AXUIElement] ?? []
let model = windows.compactMap { get($0, kAXTitleAttribute) as? String }.first { $0.hasPrefix("EOS ") && !$0.hasPrefix("EOS Utility") } ?? ""
// The live view is the window with the Live View / Compose switch; the record button is its lowest-left button.
let live = windows.first { w in all(w).contains { (get($0, kAXTitleAttribute) as? String) == "Compose" } }
    ?? windows.first { (get($0, kAXTitleAttribute) as? String)?.contains("Live View") == true }
if live == nil, what == "open", let w = windows.first(where: { (get($0, kAXTitleAttribute) as? String) == model && model != "" }) {
    // Canon leaves this button out of the window's list, but it answers when asked what is at its place.
    let f = frame(w)
    for up in stride(from: 60.0, to: f.height - 40, by: 10) {
        var hit: AXUIElement?
        guard AXUIElementCopyElementAtPosition(app, Float(f.minX + 60), Float(f.maxY - up), &hit) == .success, let hit,
              (get(hit, kAXRoleAttribute) as? String) == kAXButtonRole,
              (get(hit, kAXTitleAttribute) as? String)?.contains("Live View") == true else { continue }
        // Greyed out: the camera itself is busy (recording, showing its menu or a picture, or asleep).
        if (get(hit, kAXEnabledAttribute) as? Bool) == false { done(["state": "busy", "model": model]) }
        AXUIElementPerformAction(hit, kAXPressAction as CFString)
        done(["state": "opened", "model": model])
    }
}
guard let live else { done(["state": "no live view", "model": model]) }
let parts = all(live), box = frame(live)
let record = parts.filter {
    let f = frame($0)
    return (get($0, kAXRoleAttribute) as? String) == kAXButtonRole && f.width > 50 && f.minX - box.minX < 30 && f.minY > box.midY
}.min { frame($0).minX < frame($1).minX }
guard let record else { done(["state": "no live view", "model": model]) }
let on = get(record, kAXEnabledAttribute) as? Bool ?? false
let says = parts.filter { (get($0, kAXRoleAttribute) as? String) == kAXStaticTextRole && frame($0).minY > box.maxY - 60 }
    .compactMap { get($0, kAXValueAttribute) as? String }.filter { !$0.isEmpty }.joined(separator: " ")
if what == "press" {
    if !on { done(["state": "blocked", "model": model, "says": says]) }
    let r = AXUIElementPerformAction(record, kAXPressAction as CFString)
    // EOS Utility may answer late because it is already busy with the camera.
    done(["state": r == .success || r == .cannotComplete ? "pressed" : "failed", "model": model])
}
done(["state": on ? "ready" : "blocked", "model": model, "says": says])
