// The camera as a video device (Canon's EOS Webcam Utility service makes the camera one), for a picture of what it sees.
// film_cam list            Prints the names of the video devices.
// film_cam view NAME       Writes small JPEG pictures, each after its length (4 bytes, big-endian), until stdin closes.
import AVFoundation
import CoreImage

setbuf(stdout, nil)
let kinds: [AVCaptureDevice.DeviceType] = [.external, .builtInWideAngleCamera, .continuityCamera]
let found = AVCaptureDevice.DiscoverySession(deviceTypes: kinds, mediaType: .video, position: .unspecified).devices
let args = CommandLine.arguments
if args.count == 2, args[1] == "list" {
    found.forEach { print($0.localizedName) }
    exit(0)
}
guard args.count == 3, args[1] == "view", let device = found.first(where: { $0.localizedName == args[2] }) else { exit(3) }

let asked = DispatchSemaphore(value: 0)
var allowed = false
AVCaptureDevice.requestAccess(for: .video) { allowed = $0; asked.signal() }
asked.wait()
if !allowed { exit(5) }

final class Out: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    let ci = CIContext(), space = CGColorSpace(name: CGColorSpace.sRGB)!
    var last = Date.distantPast
    func captureOutput(_: AVCaptureOutput, didOutput b: CMSampleBuffer, from _: AVCaptureConnection) {
        guard Date().timeIntervalSince(last) > 0.12, let p = CMSampleBufferGetImageBuffer(b) else { return }
        last = Date()
        let scale = min(1, 640 / CGFloat(CVPixelBufferGetWidth(p)))
        let image = CIImage(cvPixelBuffer: p).transformed(by: CGAffineTransform(scaleX: scale, y: scale))
        let quality = [CIImageRepresentationOption(rawValue: kCGImageDestinationLossyCompressionQuality as String): 0.6]
        guard let jpeg = ci.jpegRepresentation(of: image, colorSpace: space, options: quality) else { return }
        var size = UInt32(jpeg.count).bigEndian
        let all = Data(bytes: &size, count: 4) + jpeg
        all.withUnsafeBytes { if fwrite($0.baseAddress, 1, all.count, stdout) != all.count { exit(0) } }
        fflush(stdout)
    }
}
let session = AVCaptureSession(), output = AVCaptureVideoDataOutput(), out = Out()
do { session.addInput(try AVCaptureDeviceInput(device: device)) } catch { exit(4) }
output.alwaysDiscardsLateVideoFrames = true
output.setSampleBufferDelegate(out, queue: DispatchQueue(label: "cam"))
session.addOutput(output)
session.startRunning()
NotificationCenter.default.addObserver(forName: AVCaptureDevice.wasDisconnectedNotification, object: device, queue: .main) { _ in exit(3) }
DispatchQueue.global().async { while readLine() != nil {}; exit(0) }    // the station closed the pipe
RunLoop.main.run()
