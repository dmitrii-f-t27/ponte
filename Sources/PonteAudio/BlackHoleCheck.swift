import CryptoKit
import Foundation
import PonteCore

/// BlackHole is the virtual microphone the call app listens to (Ponte plays translated speech into it).
/// Install: official signed package (built-in 1-click setup) or `brew install --cask blackhole-2ch && sudo killall -9 coreaudiod`,
/// then pick "BlackHole 2ch" as the microphone in Zoom / Meet / Telegram / WhatsApp.
public enum BlackHoleCheck {
    public static let installCommand = "brew install --cask blackhole-2ch && sudo killall -9 coreaudiod"
    public static let reloadCommand = "sudo killall -9 coreaudiod"
    public static let pkgURL = URL(string: "https://existential.audio/downloads/BlackHole2ch-0.7.1.pkg")!
    public static let pkgSHA256 = "57b540f27a3e29c37e310e01bee0fdfab76733087e47f997ef9dccf851400dcf"

    public static var defaultPlugInDirectories: [String] {
        [
            "/Library/Audio/Plug-Ins/HAL",
            (NSHomeDirectory() as NSString).appendingPathComponent("Library/Audio/Plug-Ins/HAL"),
        ]
    }

    public enum ReloadResult: Equatable, Sendable {
        case reloaded
        case cancelled
        case failed(String)
    }

    /// The BlackHole device Ponte can play into, or nil when BlackHole is not active in HAL.
    /// Prefers "BlackHole 2ch"; any BlackHole variant with output channels is accepted (AudioRules.pickBlackHoleIndex).
    public static func find(in catalog: AudioDeviceCatalog) -> AudioDevice? {
        let all = catalog.devices()
        let i = AudioRules.pickBlackHoleIndex(names: all.map(\.name), outputChannels: all.map(\.outputChannels))
        return i >= 0 ? all[i] : nil
    }

    public static func isInstalled(in catalog: AudioDeviceCatalog) -> Bool {
        find(in: catalog) != nil
    }

    /// True if a BlackHole `.driver` bundle exists in the CoreAudio HAL plug-in directories on disk
    /// (for instance right after `brew install --cask blackhole-2ch`, before `coreaudiod` restarts).
    public static func isDriverOnDisk(in directories: [String] = defaultPlugInDirectories) -> Bool {
        let fm = FileManager.default
        for dir in directories {
            guard let entries = try? fm.contentsOfDirectory(atPath: dir) else { continue }
            if AudioRules.hasBlackHoleDriver(entries: entries) { return true }
        }
        return false
    }

    /// Verifies exact file size, SHA-256 digest, and Apple Developer ID Installer signature of `BlackHole2ch-0.7.1.pkg`.
    public static func verifyPackage(at fileURL: URL) -> Bool {
        guard let data = try? Data(contentsOf: fileURL) else { return false }
        let digest = SHA256.hash(data: data)
        let hex = digest.map { String(format: "%02x", $0) }.joined()
        let sigOK = checkPackageSignature(at: fileURL)
        return AudioRules.blackHolePkgOK(sizeBytes: data.count, shaMatches: hex == pkgSHA256, sigOK: sigOK)
    }

    /// Restarts `coreaudiod` via native macOS administrator prompt so newly installed HAL drivers load without rebooting.
    public static func reloadCoreAudio() async -> ReloadResult {
        await runAdminOsascript(["-e", "do shell script \"/usr/bin/killall -9 coreaudiod\" with administrator privileges"])
    }

    /// Downloads, verifies, and installs the official signed `BlackHole2ch-0.7.1.pkg`, then restarts `coreaudiod`.
    public static func installAndReload() async -> ReloadResult {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent("ponte-bh-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tempDir) }
        do {
            try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
            let (data, response) = try await URLSession.shared.data(from: pkgURL)
            if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
                return .failed("Не удалось скачать BlackHole (HTTP \(http.statusCode)).")
            }
            let pkgFile = tempDir.appendingPathComponent("BlackHole2ch-0.7.1.pkg")
            try data.write(to: pkgFile, options: .atomic)
            guard verifyPackage(at: pkgFile) else {
                return .failed("Не удалось проверить подпись пакета BlackHole.")
            }
            let script = """
            on run argv
                set pkgPath to item 1 of argv
                do shell script "/usr/sbin/installer -pkg " & quoted form of pkgPath & " -target / && /usr/bin/killall -9 coreaudiod" with administrator privileges
            end run
            """
            return await runAdminOsascript(["-e", script, pkgFile.path])
        } catch {
            return .failed("Не удалось скачать BlackHole: \(error.localizedDescription)")
        }
    }

    private static func checkPackageSignature(at fileURL: URL) -> Bool {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/sbin/pkgutil")
        process.arguments = ["--check-signature", fileURL.path]
        let out = Pipe()
        process.standardOutput = out
        process.standardError = out
        do {
            try process.run()
            let data = out.fileHandleForReading.readDataToEndOfFile()
            process.waitUntilExit()
            guard process.terminationStatus == 0 else { return false }
            let text = String(decoding: data, as: UTF8.self)
            return text.contains("Q5C99V536K")
        } catch {
            return false
        }
    }

    private static func runAdminOsascript(_ arguments: [String]) async -> ReloadResult {
        let result: (status: Int32, stderr: String, launchError: String?) = await Task.detached(priority: .userInitiated) {
            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
            process.arguments = arguments
            let errPipe = Pipe()
            process.standardOutput = Pipe()
            process.standardError = errPipe
            do {
                try process.run()
                let errData = errPipe.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                let errText = String(decoding: errData, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
                return (process.terminationStatus, errText, nil)
            } catch {
                return (-1, "", error.localizedDescription)
            }
        }.value

        if let launchError = result.launchError {
            return .failed(launchError)
        }
        if result.status == 0 {
            try? await Task.sleep(for: .milliseconds(600))
            return .reloaded
        }
        if result.stderr.contains("(-128)") || result.stderr.localizedCaseInsensitiveContains("User canceled") {
            return .cancelled
        }
        return .failed(result.stderr.isEmpty ? "Код выхода \(result.status)" : result.stderr)
    }
}
