import CryptoKit
import Foundation
import PonteCore

public final class SupertonicModelStore: @unchecked Sendable {
    public static let archiveURL = URL(
        string: "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2")!
    public static let archiveSHA256 = "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427"
    public static let requiredFiles: [String] = [
        "duration_predictor.int8.onnx",
        "text_encoder.int8.onnx",
        "vector_estimator.int8.onnx",
        "vocoder.int8.onnx",
        "tts.json",
        "unicode_indexer.bin",
        "voice.bin",
    ]

    public let directory: URL
    private let lock = NSLock()
    private var activeTask: Task<Void, Error>?

    public static var defaultDirectory: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support", isDirectory: true)
        return base.appendingPathComponent("Ponte/Voices/supertonic-3-int8", isDirectory: true)
    }

    public init(directory: URL = SupertonicModelStore.defaultDirectory) {
        self.directory = directory
    }

    public var isInstalled: Bool {
        Self.containsValidFiles(in: directory)
    }

    public static func containsValidFiles(in dir: URL) -> Bool {
        let fm = FileManager.default
        for name in requiredFiles {
            let fileURL = dir.appendingPathComponent(name)
            guard let attrs = try? fm.attributesOfItem(atPath: fileURL.path),
                  let type = attrs[.type] as? FileAttributeType, type == .typeRegular,
                  let size = attrs[.size] as? NSNumber, size.intValue > 0 else {
                return false
            }
        }
        return true
    }

    public func download(onProgress: @escaping @Sendable (Double) -> Void = { _ in }) async throws {
        if isInstalled {
            onProgress(1.0)
            return
        }
        let task: Task<Void, Error> = lock.withLock {
            if let existing = activeTask { return existing }
            let created = Task { [self] in
                defer { lock.withLock { activeTask = nil } }
                try await performDownloadAndInstall(onProgress: onProgress)
            }
            activeTask = created
            return created
        }
        try await task.value
    }

    private func performDownloadAndInstall(onProgress: @Sendable @escaping (Double) -> Void) async throws {
        let fm = FileManager.default
        let stage = FileManager.default.temporaryDirectory
            .appendingPathComponent("ponte-supertonic-\(UUID().uuidString)", isDirectory: true)
        try fm.createDirectory(at: stage, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: stage) }

        let archivePath = stage.appendingPathComponent("supertonic-3.tar.bz2")
        onProgress(0.0)
        try await DownloadSession.download(from: Self.archiveURL, to: archivePath) { fraction in
            onProgress(min(0.9, max(0.0, fraction * 0.9)))
        }

        let attrs = try fm.attributesOfItem(atPath: archivePath.path)
        let byteCount = (attrs[.size] as? NSNumber)?.intValue ?? 0
        guard SpeechRules.supertonicArchiveOK(bytes: byteCount) else {
            throw PonteSpeechError.synthesisFailed("неверный размер архива Supertonic 3 (\(byteCount) байт)")
        }

        let digest = try Self.sha256Hex(of: archivePath)
        guard digest == Self.archiveSHA256 else {
            throw PonteSpeechError.synthesisFailed("повреждена контрольная сумма архива Supertonic 3")
        }
        onProgress(0.94)

        let extractDir = stage.appendingPathComponent("extract", isDirectory: true)
        try fm.createDirectory(at: extractDir, withIntermediateDirectories: true)
        try await Task.detached(priority: .userInitiated) {
            try Self.runTar(archive: archivePath, into: extractDir)
        }.value

        guard let sourceDir = Self.locateModelDirectory(under: extractDir) else {
            throw PonteSpeechError.synthesisFailed("в архиве Supertonic 3 отсутствуют файлы модели")
        }

        let parent = directory.deletingLastPathComponent()
        try fm.createDirectory(at: parent, withIntermediateDirectories: true)
        let pendingDir = parent.appendingPathComponent(".supertonic-staging-\(UUID().uuidString)", isDirectory: true)
        try? fm.removeItem(at: pendingDir)
        try fm.copyItem(at: sourceDir, to: pendingDir)
        guard Self.containsValidFiles(in: pendingDir) else {
            try? fm.removeItem(at: pendingDir)
            throw PonteSpeechError.synthesisFailed("неполная распаковка Supertonic 3")
        }

        if fm.fileExists(atPath: directory.path) {
            _ = try fm.replaceItemAt(directory, withItemAt: pendingDir)
        } else {
            try fm.moveItem(at: pendingDir, to: directory)
        }
        onProgress(1.0)
    }

    private static func sha256Hex(of url: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var hasher = SHA256()
        while true {
            let chunk = try handle.read(upToCount: 1_048_576)
            guard let chunk, !chunk.isEmpty else { break }
            hasher.update(data: chunk)
        }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }

    private static func runTar(archive: URL, into destination: URL) throws {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/tar")
        process.arguments = ["-xjf", archive.path, "-C", destination.path]
        let stderr = Pipe()
        process.standardError = stderr
        try process.run()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else {
            let errText = String(data: stderr.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
            throw PonteSpeechError.synthesisFailed("ошибка распаковки Supertonic 3: \(errText.trimmingCharacters(in: .whitespacesAndNewlines))")
        }
    }

    private static func locateModelDirectory(under root: URL) -> URL? {
        if containsValidFiles(in: root) { return root }
        let fm = FileManager.default
        guard let entries = try? fm.contentsOfDirectory(at: root, includingPropertiesForKeys: [.isDirectoryKey]) else {
            return nil
        }
        for entry in entries {
            let isDir = (try? entry.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) ?? false
            if isDir, let found = locateModelDirectory(under: entry) {
                return found
            }
        }
        return nil
    }
}

private final class DownloadSession: NSObject, URLSessionDownloadDelegate, @unchecked Sendable {
    private let destination: URL
    private let onProgress: @Sendable (Double) -> Void
    private let lock = NSLock()
    private var continuation: CheckedContinuation<Void, Error>?
    private var session: URLSession?
    private var lastReportedFraction: Double = -1

    private init(destination: URL, onProgress: @escaping @Sendable (Double) -> Void) {
        self.destination = destination
        self.onProgress = onProgress
    }

    static func download(from url: URL, to destination: URL, onProgress: @escaping @Sendable (Double) -> Void) async throws {
        let delegate = DownloadSession(destination: destination, onProgress: onProgress)
        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 60
        config.timeoutIntervalForResource = 600
        let session = URLSession(configuration: config, delegate: delegate, delegateQueue: nil)
        delegate.lock.withLock { delegate.session = session }
        defer { session.finishTasksAndInvalidate() }
        try await withCheckedThrowingContinuation { cont in
            delegate.lock.withLock { delegate.continuation = cont }
            session.downloadTask(with: url).resume()
        }
    }

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask,
                    didWriteData bytesWritten: Int64, totalBytesWritten: Int64, totalBytesExpectedToWrite: Int64) {
        let expected = totalBytesExpectedToWrite > 0 ? totalBytesExpectedToWrite : Int64(SpeechRules.supertonicArchiveBytes)
        let fraction = min(1.0, max(0.0, Double(totalBytesWritten) / Double(expected)))
        let shouldReport = lock.withLock { () -> Bool in
            guard fraction - lastReportedFraction >= 0.01 || fraction >= 1.0 else { return false }
            lastReportedFraction = fraction
            return true
        }
        if shouldReport {
            onProgress(fraction)
        }
    }

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask,
                    didFinishDownloadingTo location: URL) {
        do {
            if let http = downloadTask.response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
                throw PonteSpeechError.synthesisFailed("не удалось скачать Supertonic 3 (HTTP \(http.statusCode))")
            }
            let fm = FileManager.default
            try? fm.removeItem(at: destination)
            try fm.moveItem(at: location, to: destination)
            resumeOnce(with: .success(()))
        } catch {
            resumeOnce(with: .failure(error))
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        if let error {
            resumeOnce(with: .failure(error))
        }
    }

    private func resumeOnce(with result: Result<Void, Error>) {
        let cont = lock.withLock { () -> CheckedContinuation<Void, Error>? in
            let c = continuation
            continuation = nil
            return c
        }
        cont?.resume(with: result)
    }
}
