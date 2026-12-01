import AppKit
import CoreGraphics
import Foundation
import ScreenCaptureKit
import Vision

func recognizeCodeAndText(from cgImage: CGImage) throws -> String {
    var collected: [(minX: CGFloat, midY: CGFloat, text: String)] = []
    let req = VNRecognizeTextRequest { request, _ in
        guard let observations = request.results as? [VNRecognizedTextObservation] else { return }
        for obs in observations {
            if let top = obs.topCandidates(1).first {
                let raw = top.string.trimmingCharacters(in: .newlines)
                if !raw.trimmingCharacters(in: .whitespaces).isEmpty {
                    collected.append((minX: obs.boundingBox.minX, midY: obs.boundingBox.midY, text: raw))
                }
            }
        }
    }
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = false
    req.recognitionLanguages = ["en-US", "ru-RU", "pt-BR", "es-ES"]

    let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
    try handler.perform([req])

    guard !collected.isEmpty else { return "" }

    let sorted = collected.sorted { a, b in
        if abs(a.midY - b.midY) > 0.013 {
            return a.midY > b.midY
        }
        return a.minX < b.minX
    }

    // Group horizontally-adjacent tokens on the same visual line & preserve relative left indentation
    let baseX = sorted.map(\.minX).min() ?? 0.0
    var lines: [String] = []
    var curY: CGFloat?
    var curParts: [String] = []
    var curFirstX: CGFloat = baseX

    for item in sorted {
        if let y = curY, abs(item.midY - y) <= 0.013 {
            curParts.append(item.text)
        } else {
            if !curParts.isEmpty {
                let indentSpaces = max(0, min(24, Int(round((curFirstX - baseX) * 60.0))))
                lines.append(String(repeating: " ", count: indentSpaces) + curParts.joined(separator: " "))
            }
            curY = item.midY
            curFirstX = item.minX
            curParts = [item.text]
        }
    }
    if !curParts.isEmpty {
        let indentSpaces = max(0, min(24, Int(round((curFirstX - baseX) * 60.0))))
        lines.append(String(repeating: " ", count: indentSpaces) + curParts.joined(separator: " "))
    }

    return lines.joined(separator: "\n")
}

func recognizeFromFile(_ imageURL: URL) throws -> String {
    guard let image = NSImage(contentsOf: imageURL),
          let cgImage = image.cgImage(forProposedRect: nil, context: nil, hints: nil)
    else {
        throw NSError(
            domain: "ScreenOCR",
            code: 2,
            userInfo: [NSLocalizedDescriptionKey: "Failed to decode image at \(imageURL.path)"]
        )
    }
    return try recognizeCodeAndText(from: cgImage)
}

@available(macOS 14.0, *)
func captureScreenExcludingPonte() -> CGImage? {
    let sem = DispatchSemaphore(value: 0)
    final class Box: @unchecked Sendable { var image: CGImage? }
    let box = Box()

    Task {
        defer { sem.signal() }
        guard let content = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true),
              let display = content.displays.first
        else { return }

        let excludedApps = content.applications.filter {
            $0.bundleIdentifier == "app.ponte.translator"
        }
        let filter = SCContentFilter(display: display, excludingApplications: excludedApps, exceptingWindows: [])
        let cfg = SCStreamConfiguration()
        cfg.width = display.width * 2
        cfg.height = display.height * 2
        cfg.showsCursor = false

        if let shot = try? await SCScreenshotManager.captureImage(contentFilter: filter, configuration: cfg) {
            box.image = shot
        }
    }
    _ = sem.wait(timeout: .now() + 8.0)
    return box.image
}

let args = CommandLine.arguments
guard args.count >= 2 else {
    fputs("Usage: ScreenOCR <capture [out.png] | file <image_path>>\n", stderr)
    exit(1)
}

let mode = args[1]
do {
    if mode == "capture" {
        if !CGPreflightScreenCaptureAccess() {
            _ = CGRequestScreenCaptureAccess()
            fputs("Screen Recording permission not granted for Ponte.\n", stderr)
            exit(4)
        }

        if #available(macOS 14.0, *), let directCG = captureScreenExcludingPonte() {
            let text = try recognizeCodeAndText(from: directCG)
            print(text)
            exit(0)
        }

        let callerProvidedPath = args.count >= 3
        let outPath = callerProvidedPath
            ? args[2]
            : (NSTemporaryDirectory() as NSString).appendingPathComponent("ponte_screen_\(UUID().uuidString).png")
        defer {
            if !callerProvidedPath {
                try? FileManager.default.removeItem(atPath: outPath)
            }
        }

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
        proc.arguments = ["-x", outPath]
        try proc.run()
        proc.waitUntilExit()
        guard proc.terminationStatus == 0, FileManager.default.fileExists(atPath: outPath) else {
            fputs("Screen capture failed or Screen Recording permission denied.\n", stderr)
            exit(3)
        }
        let text = try recognizeFromFile(URL(fileURLWithPath: outPath))
        print(text)
    } else if mode == "file", args.count >= 3 {
        let text = try recognizeFromFile(URL(fileURLWithPath: args[2]))
        print(text)
    } else {
        let text = try recognizeFromFile(URL(fileURLWithPath: args[1]))
        print(text)
    }
} catch {
    fputs("OCR error: \(error.localizedDescription)\n", stderr)
    exit(2)
}
