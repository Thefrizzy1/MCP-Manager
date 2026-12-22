// Records one microphone to a WAV file through macOS itself. ffmpeg's own macOS input drops pieces of sound.
// film_mic list | film_mic listen NAME | film_mic record NAME FILE     Prints "level LOUDNESS PEAK" in dB about 40 times a second; stops when stdin closes or gets a line.
import AVFoundation

setbuf(stdout, nil)
func fail(_ why: String) -> Never { print("error \(why)"); exit(1) }

let kinds: [AVCaptureDevice.DeviceType] = [.microphone, .external]
let found = AVCaptureDevice.DiscoverySession(deviceTypes: kinds, mediaType: .audio, position: .unspecified).devices
let args = CommandLine.arguments
if args.count == 2, args[1] == "list" {
    found.forEach { print($0.localizedName) }
    exit(0)
}
let file = args.count == 4 && args[1] == "record" ? args[3] : nil
guard file != nil || (args.count == 3 && args[1] == "listen") else { fail("usage: list | listen NAME | record NAME FILE") }
guard let device = found.first(where: { $0.localizedName == args[2] }) else { fail("\(args[2]) is not connected") }

let asked = DispatchSemaphore(value: 0)
var allowed = false
AVCaptureDevice.requestAccess(for: .audio) { allowed = $0; asked.signal() }
asked.wait()
if !allowed { fail("macOS does not allow this program to use the microphone") }

final class Recorder: NSObject, AVCaptureFileOutputRecordingDelegate {
    func fileOutput(_ o: AVCaptureFileOutput, didStartRecordingTo u: URL, from c: [AVCaptureConnection]) { print("started") }
    func fileOutput(_ o: AVCaptureFileOutput, didFinishRecordingTo u: URL, from c: [AVCaptureConnection], error: Error?) {
        let kept = (error as NSError?)?.userInfo[AVErrorRecordingSuccessfullyFinishedKey] as? Bool ?? (error == nil)
        if let error, !kept { fail(error.localizedDescription) }
        print("finished")
        exit(0)
    }
}

let session = AVCaptureSession(), output = AVCaptureAudioFileOutput(), recorder = Recorder()
do { session.addInput(try AVCaptureDeviceInput(device: device)) } catch { fail(error.localizedDescription) }
// Measured here from the samples: the levels macOS reports lag behind the voice.
final class Meter: NSObject, AVCaptureAudioDataOutputSampleBufferDelegate {
    var sum = 0.0, peak = 0.0, n = 0
    func captureOutput(_: AVCaptureOutput, didOutput b: CMSampleBuffer, from _: AVCaptureConnection) {
        guard let block = CMSampleBufferGetDataBuffer(b) else { return }
        var length = 0, p: UnsafeMutablePointer<CChar>?
        guard CMBlockBufferGetDataPointer(block, atOffset: 0, lengthAtOffsetOut: &length, totalLengthOut: nil, dataPointerOut: &p) == noErr,
              let p else { return }
        p.withMemoryRebound(to: Float.self, capacity: length / 4) { x in
            for i in 0..<length / 4 {
                let v = Double(abs(x[i]))
                sum += v * v
                if v > peak { peak = v }
            }
        }
        n += length / 4
        if n < 1200 { return }
        func db(_ v: Double) -> String { String(format: "%.1f", v > 1e-6 ? 20 * log10(v) : -120) }
        print("level \(db((sum / Double(n)).squareRoot())) \(db(peak))")
        (sum, peak, n) = (0, 0, 0)
    }
}
let meter = Meter(), tap = AVCaptureAudioDataOutput()
tap.audioSettings = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 48000, AVNumberOfChannelsKey: 1,
                     AVLinearPCMBitDepthKey: 32, AVLinearPCMIsFloatKey: true, AVLinearPCMIsBigEndianKey: false,
                     AVLinearPCMIsNonInterleaved: false]
tap.setSampleBufferDelegate(meter, queue: DispatchQueue(label: "meter", qos: .userInteractive))
session.addOutput(tap)
if file != nil { session.addOutput(output) }
output.audioSettings = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 48000, AVLinearPCMBitDepthKey: 24,
                        AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false, AVLinearPCMIsNonInterleaved: false]
session.startRunning()
if let file { output.startRecording(to: URL(fileURLWithPath: file), outputFileType: .wav, recordingDelegate: recorder) } else { print("started") }
func finish() { if file == nil || !output.isRecording { exit(0) } else { output.stopRecording() } }
NotificationCenter.default.addObserver(forName: AVCaptureDevice.wasDisconnectedNotification, object: device, queue: .main) { _ in finish() }
signal(SIGINT, SIG_IGN)     // Ctrl-C in the terminal reaches the station, which stops this properly
DispatchQueue.global().async { _ = readLine(); DispatchQueue.main.async { finish() } }
RunLoop.main.run()
