// Takes movie clips off a camera on the cable through macOS itself (the same way Image Capture does), so no card
// reader and no clicking in EOS Utility is needed. EOS Utility must have let go of the camera first.
// film_fetch list                 Prints one JSON line per movie on the camera: {"name", "size", "made"} (made = seconds since 1970).
// film_fetch get DIR NAME...      Copies those movies into DIR. Prints "progress NAME PERCENT" and "got NAME" / "failed NAME why".
// Ends with "done", or "error WHY" and exit code 1. Nothing on the camera is changed or deleted.
import Foundation
import ImageCaptureCore

setbuf(stdout, nil)
func fail(_ why: String) -> Never { print("error \(why)"); exit(1) }
let args = Array(CommandLine.arguments.dropFirst())
guard args.first == "list" || (args.first == "get" && args.count >= 3) else { fail("usage: list | get DIR NAME...") }
let wanted = Set(args.dropFirst(2)), target = args.count > 1 ? URL(fileURLWithPath: args[1]) : URL(fileURLWithPath: "/tmp")
let movies: Set<String> = ["mp4", "mov"]

final class Fetch: NSObject, ICDeviceBrowserDelegate, ICCameraDeviceDelegate, ICCameraDeviceDownloadDelegate {
    let browser = ICDeviceBrowser()
    var camera: ICCameraDevice?
    var left: [ICCameraFile] = [], shown = -1

    func start() {
        browser.delegate = self
        browser.browsedDeviceTypeMask = ICDeviceTypeMask(rawValue: ICDeviceTypeMask.camera.rawValue | ICDeviceLocationTypeMask.local.rawValue)!
        browser.start()
        // No camera after a while: say so instead of waiting for ever.
        DispatchQueue.main.asyncAfter(deadline: .now() + 25) { if self.camera == nil { fail("macOS does not see a camera on the cable (is EOS Utility still holding it?)") } }
    }
    func deviceBrowser(_: ICDeviceBrowser, didAdd device: ICDevice, moreComing _: Bool) {
        guard camera == nil, let cam = device as? ICCameraDevice else { return }
        camera = cam
        cam.delegate = self
        cam.requestOpenSession()
    }
    func deviceBrowser(_: ICDeviceBrowser, didRemove device: ICDevice, moreGoing _: Bool) { if device === camera { fail("the camera was unplugged") } }
    func device(_: ICDevice, didOpenSessionWithError error: Error?) { if let error { fail("the camera did not open: \(error.localizedDescription)") } }
    func device(_: ICDevice, didCloseSessionWithError _: Error?) {}
    func didRemove(_: ICDevice) {}
    func cameraDevice(_: ICCameraDevice, didAdd _: [ICCameraItem]) {}
    func cameraDevice(_: ICCameraDevice, didRemove _: [ICCameraItem]) {}
    func cameraDevice(_: ICCameraDevice, didRenameItems _: [ICCameraItem]) {}
    func cameraDevice(_: ICCameraDevice, didReceiveThumbnail _: CGImage?, for _: ICCameraItem, error _: Error?) {}
    func cameraDevice(_: ICCameraDevice, didReceiveMetadata _: [AnyHashable: Any]?, for _: ICCameraItem, error _: Error?) {}
    func cameraDevice(_: ICCameraDevice, didReceivePTPEvent _: Data) {}
    func cameraDeviceDidChangeCapability(_: ICCameraDevice) {}
    func cameraDeviceDidRemoveAccessRestriction(_: ICDevice) {}
    func cameraDeviceDidEnableAccessRestriction(_: ICDevice) { fail("the camera is locked") }

    func deviceDidBecomeReady(withCompleteContentCatalog cam: ICCameraDevice) {
        let files = (cam.mediaFiles ?? []).compactMap { $0 as? ICCameraFile }
            .filter { movies.contains(($0.name ?? "").split(separator: ".").last.map { $0.lowercased() } ?? "") }
        if args[0] == "list" {
            for f in files {
                let line: [String: Any] = ["name": f.name ?? "", "size": f.fileSize, "made": (f.creationDate ?? f.modificationDate ?? Date.distantPast).timeIntervalSince1970]
                print(String(data: try! JSONSerialization.data(withJSONObject: line), encoding: .utf8)!)
            }
            print("done"); exit(0)
        }
        left = files.filter { wanted.contains($0.name ?? "") }
        for name in wanted.subtracting(left.compactMap { $0.name }) { print("failed \(name) it is not on the camera") }
        next()
    }
    func next() {
        guard let file = left.first, let cam = camera else { print("done"); exit(0) }
        shown = -1
        cam.requestDownloadFile(file, options: [.downloadsDirectoryURL: target, .saveAsFilename: file.name ?? "clip.mp4", .overwrite: true],
                                downloadDelegate: self, didDownloadSelector: #selector(ICCameraDeviceDownloadDelegate.didDownloadFile(_:error:options:contextInfo:)), contextInfo: nil)
    }
    func didReceiveDownloadProgress(for file: ICCameraFile, downloadedBytes: off_t, maxBytes: off_t) {
        let pct = maxBytes > 0 ? Int(downloadedBytes * 100 / maxBytes) : 0
        if pct != shown { shown = pct; print("progress \(file.name ?? "") \(pct)") }
    }
    func didDownloadFile(_ file: ICCameraFile, error: Error?, options _: [String: Any] = [:], contextInfo _: UnsafeMutableRawPointer?) {
        if let error { print("failed \(file.name ?? "") \(error.localizedDescription)") } else { print("got \(file.name ?? "")") }
        left.removeFirst()
        next()
    }
}

let fetch = Fetch()
fetch.start()
RunLoop.main.run()
