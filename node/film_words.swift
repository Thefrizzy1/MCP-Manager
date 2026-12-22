// Turns the speech in a sound or video file into text, on this Mac (macOS 26 or newer), nothing leaves it.
// film_words FILE [LOCALE]     Prints JSON lines: {"start": seconds, "end": seconds, "text": "..."}; "error ..." on failure.
import AVFoundation
import Speech

setbuf(stdout, nil)
func fail(_ why: String) -> Never { print("error \(why)"); exit(1) }
let args = CommandLine.arguments
guard args.count >= 2 else { fail("usage: film_words FILE [LOCALE]") }
let url = URL(fileURLWithPath: args[1])
let wanted = Locale(identifier: args.count > 2 ? args[2] : "en-US")

func run() async throws {
    guard let locale = await SpeechTranscriber.supportedLocale(equivalentTo: wanted) else { fail("this language is not supported on this Mac") }
    let transcriber = SpeechTranscriber(locale: locale, transcriptionOptions: [], reportingOptions: [], attributeOptions: [.audioTimeRange])
    if let request = try await AssetInventory.assetInstallationRequest(supporting: [transcriber]) {
        try await request.downloadAndInstall()          // the language model, once
    }
    let analyzer = SpeechAnalyzer(modules: [transcriber])
    let file = try AVAudioFile(forReading: url)
    let reading = Task {
        for try await result in transcriber.results where result.isFinal {
            let text = String(result.text.characters).trimmingCharacters(in: .whitespacesAndNewlines)
            if text.isEmpty { continue }
            let line: [String: Any] = ["start": result.range.start.seconds, "end": result.range.end.seconds, "text": text]
            print(String(data: try JSONSerialization.data(withJSONObject: line), encoding: .utf8)!)
        }
    }
    if let last = try await analyzer.analyzeSequence(from: file) {
        try await analyzer.finalizeAndFinish(through: last)
    } else {
        await analyzer.cancelAndFinishNow()
    }
    try await reading.value
}

Task {
    do { try await run(); exit(0) } catch { fail(error.localizedDescription) }
}
RunLoop.main.run()
