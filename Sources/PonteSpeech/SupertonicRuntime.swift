import AVFoundation
import Darwin
import Foundation
import os
import PonteCore

// MARK: - Exact sherpa-onnx v2.0.3 C ABI layouts (verified against c-api.h via clang offsetof/sizeof)

package struct SherpaOnnxOfflineTtsVitsModelConfig {
    package var model: UnsafePointer<CChar>? = nil
    package var lexicon: UnsafePointer<CChar>? = nil
    package var tokens: UnsafePointer<CChar>? = nil
    package var data_dir: UnsafePointer<CChar>? = nil
    package var noise_scale: Float = 0
    package var noise_scale_w: Float = 0
    package var length_scale: Float = 0
    package var dict_dir: UnsafePointer<CChar>? = nil
    package init() {}
}

package struct SherpaOnnxOfflineTtsMatchaModelConfig {
    package var acoustic_model: UnsafePointer<CChar>? = nil
    package var vocoder: UnsafePointer<CChar>? = nil
    package var lexicon: UnsafePointer<CChar>? = nil
    package var tokens: UnsafePointer<CChar>? = nil
    package var data_dir: UnsafePointer<CChar>? = nil
    package var noise_scale: Float = 0
    package var length_scale: Float = 0
    package var dict_dir: UnsafePointer<CChar>? = nil
    package init() {}
}

package struct SherpaOnnxOfflineTtsKokoroModelConfig {
    package var model: UnsafePointer<CChar>? = nil
    package var voices: UnsafePointer<CChar>? = nil
    package var tokens: UnsafePointer<CChar>? = nil
    package var data_dir: UnsafePointer<CChar>? = nil
    package var length_scale: Float = 0
    package var dict_dir: UnsafePointer<CChar>? = nil
    package var lexicon: UnsafePointer<CChar>? = nil
    package var lang: UnsafePointer<CChar>? = nil
    package init() {}
}

package struct SherpaOnnxOfflineTtsKittenModelConfig {
    package var model: UnsafePointer<CChar>? = nil
    package var voices: UnsafePointer<CChar>? = nil
    package var tokens: UnsafePointer<CChar>? = nil
    package var data_dir: UnsafePointer<CChar>? = nil
    package var length_scale: Float = 0
    package var lexicon: UnsafePointer<CChar>? = nil
    package init() {}
}

package struct SherpaOnnxOfflineTtsZipvoiceModelConfig {
    package var tokens: UnsafePointer<CChar>? = nil
    package var encoder: UnsafePointer<CChar>? = nil
    package var decoder: UnsafePointer<CChar>? = nil
    package var vocoder: UnsafePointer<CChar>? = nil
    package var data_dir: UnsafePointer<CChar>? = nil
    package var lexicon: UnsafePointer<CChar>? = nil
    package var feat_scale: Float = 0
    package var t_shift: Float = 0
    package var target_rms: Float = 0
    package var guidance_scale: Float = 0
    package init() {}
}

package struct SherpaOnnxOfflineTtsPocketModelConfig {
    package var lm_flow: UnsafePointer<CChar>? = nil
    package var lm_main: UnsafePointer<CChar>? = nil
    package var encoder: UnsafePointer<CChar>? = nil
    package var decoder: UnsafePointer<CChar>? = nil
    package var text_conditioner: UnsafePointer<CChar>? = nil
    package var vocab_json: UnsafePointer<CChar>? = nil
    package var token_scores_json: UnsafePointer<CChar>? = nil
    package var voice_embedding_cache_capacity: Int32 = 0
    package init() {}
}

package struct SherpaOnnxOfflineTtsSupertonicModelConfig {
    package var duration_predictor: UnsafePointer<CChar>? = nil
    package var text_encoder: UnsafePointer<CChar>? = nil
    package var vector_estimator: UnsafePointer<CChar>? = nil
    package var vocoder: UnsafePointer<CChar>? = nil
    package var tts_json: UnsafePointer<CChar>? = nil
    package var unicode_indexer: UnsafePointer<CChar>? = nil
    package var voice_style: UnsafePointer<CChar>? = nil
    package init() {}
}

package struct SherpaOnnxOfflineTtsModelConfig {
    package var vits = SherpaOnnxOfflineTtsVitsModelConfig()
    package var num_threads: Int32 = 0
    package var debug: Int32 = 0
    package var provider: UnsafePointer<CChar>? = nil
    package var matcha = SherpaOnnxOfflineTtsMatchaModelConfig()
    package var kokoro = SherpaOnnxOfflineTtsKokoroModelConfig()
    package var kitten = SherpaOnnxOfflineTtsKittenModelConfig()
    package var zipvoice = SherpaOnnxOfflineTtsZipvoiceModelConfig()
    package var pocket = SherpaOnnxOfflineTtsPocketModelConfig()
    package var supertonic = SherpaOnnxOfflineTtsSupertonicModelConfig()
    package init() {}
}

package struct SherpaOnnxOfflineTtsConfig {
    package var model = SherpaOnnxOfflineTtsModelConfig()
    package var rule_fsts: UnsafePointer<CChar>? = nil
    package var max_num_sentences: Int32 = 1
    package var rule_fars: UnsafePointer<CChar>? = nil
    package var silence_scale: Float = 0.2
    package init() {}
}

package struct SherpaOnnxGeneratedAudio {
    package var samples: UnsafePointer<Float>?
    package var n: Int32
    package var sample_rate: Int32
}

package struct SherpaOnnxGenerationConfig {
    package var silence_scale: Float = 0.2
    package var speed: Float = 1.05
    package var sid: Int32 = 0
    package var reference_audio: UnsafePointer<Float>? = nil
    package var reference_audio_len: Int32 = 0
    package var reference_sample_rate: Int32 = 0
    package var reference_text: UnsafePointer<CChar>? = nil
    package var num_steps: Int32 = 8
    package var extra: UnsafePointer<CChar>? = nil
    package var phoneme_codepoints: UnsafePointer<Int32>? = nil
    package var phoneme_codepoints_lens: UnsafePointer<Int32>? = nil
    package var phoneme_codepoints_num_sentences: Int32 = 0
    package var tokens: UnsafePointer<UnsafePointer<CChar>?>? = nil
    package var tokens_lens: UnsafePointer<Int32>? = nil
    package var tokens_num_sentences: Int32 = 0
    package init() {}
}

// MARK: - Dynamic library loader

public final class SupertonicRuntime: @unchecked Sendable {
    typealias CreateOfflineTtsFn = @convention(c) (UnsafeRawPointer?) -> OpaquePointer?
    typealias DestroyOfflineTtsFn = @convention(c) (OpaquePointer?) -> Void
    typealias OfflineTtsSampleRateFn = @convention(c) (OpaquePointer?) -> Int32
    typealias OfflineTtsNumSpeakersFn = @convention(c) (OpaquePointer?) -> Int32
    typealias OfflineTtsGenerateWithConfigFn = @convention(c) (
        OpaquePointer?,
        UnsafePointer<CChar>?,
        UnsafeRawPointer?,
        UnsafeMutableRawPointer?,
        UnsafeMutableRawPointer?
    ) -> UnsafeRawPointer?
    typealias DestroyOfflineTtsGeneratedAudioFn = @convention(c) (UnsafeRawPointer?) -> Void

    private static let logger = Logger(subsystem: "app.ponte.translator", category: "supertonic-runtime")
    private static let loadLock = NSLock()
    private static var cached: SupertonicRuntime?
    private static var attempted = false

    public static var isAvailable: Bool {
        shared != nil
    }

    public static var shared: SupertonicRuntime? {
        loadLock.withLock {
            if !attempted {
                attempted = true
                cached = loadFirstAvailable()
            }
            return cached
        }
    }

    public let libraryDirectory: URL
    private let ortHandle: UnsafeMutableRawPointer
    private let sherpaHandle: UnsafeMutableRawPointer

    let createOfflineTts: CreateOfflineTtsFn
    let destroyOfflineTts: DestroyOfflineTtsFn
    let sampleRate: OfflineTtsSampleRateFn
    let numSpeakers: OfflineTtsNumSpeakersFn
    let generateWithConfig: OfflineTtsGenerateWithConfigFn
    let destroyGeneratedAudio: DestroyOfflineTtsGeneratedAudioFn

    private init?(directory: URL) {
        let ortPath = directory.appendingPathComponent("libonnxruntime.dylib").path
        let sherpaPath = directory.appendingPathComponent("libsherpa-onnx-c-api.dylib").path
        let fm = FileManager.default
        guard fm.fileExists(atPath: ortPath), fm.fileExists(atPath: sherpaPath) else { return nil }
        guard let ort = dlopen(ortPath, RTLD_NOW | RTLD_LOCAL) else {
            let reason = dlerror().map { String(cString: $0) } ?? "unknown error"
            Self.logger.warning("dlopen failed for \(ortPath, privacy: .public): \(reason, privacy: .public)")
            return nil
        }
        guard let sherpa = dlopen(sherpaPath, RTLD_NOW | RTLD_LOCAL) else {
            let reason = dlerror().map { String(cString: $0) } ?? "unknown error"
            Self.logger.warning("dlopen failed for \(sherpaPath, privacy: .public): \(reason, privacy: .public)")
            dlclose(ort)
            return nil
        }

        func symbol<T>(_ name: String, as type: T.Type) -> T? {
            guard let ptr = dlsym(sherpa, name) else {
                Self.logger.warning("missing symbol \(name, privacy: .public) in sherpa-onnx")
                return nil
            }
            return unsafeBitCast(ptr, to: T.self)
        }

        guard let createFn = symbol("SherpaOnnxCreateOfflineTts", as: CreateOfflineTtsFn.self),
              let destroyFn = symbol("SherpaOnnxDestroyOfflineTts", as: DestroyOfflineTtsFn.self),
              let rateFn = symbol("SherpaOnnxOfflineTtsSampleRate", as: OfflineTtsSampleRateFn.self),
              let speakersFn = symbol("SherpaOnnxOfflineTtsNumSpeakers", as: OfflineTtsNumSpeakersFn.self),
              let genFn = symbol("SherpaOnnxOfflineTtsGenerateWithConfig", as: OfflineTtsGenerateWithConfigFn.self),
              let destroyAudioFn = symbol("SherpaOnnxDestroyOfflineTtsGeneratedAudio", as: DestroyOfflineTtsGeneratedAudioFn.self) else {
            dlclose(sherpa)
            dlclose(ort)
            return nil
        }

        self.libraryDirectory = directory
        self.ortHandle = ort
        self.sherpaHandle = sherpa
        self.createOfflineTts = createFn
        self.destroyOfflineTts = destroyFn
        self.sampleRate = rateFn
        self.numSpeakers = speakersFn
        self.generateWithConfig = genFn
        self.destroyGeneratedAudio = destroyAudioFn
    }

    deinit {
        dlclose(sherpaHandle)
        dlclose(ortHandle)
    }

    package static func candidateDirectories() -> [URL] {
        var dirs: [URL] = []
        if let env = ProcessInfo.processInfo.environment["PONTE_SHERPA_LIB_DIR"], !env.isEmpty {
            dirs.append(URL(fileURLWithPath: env, isDirectory: true))
        }
        if let fw = Bundle.main.privateFrameworksPath {
            dirs.append(URL(fileURLWithPath: fw, isDirectory: true))
        }
        if let execDir = Bundle.main.executableURL?.deletingLastPathComponent() {
            dirs.append(execDir.appendingPathComponent("../Frameworks", isDirectory: true).standardizedFileURL)
        }
        let repoRoot = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
        dirs.append(repoRoot.appendingPathComponent("Vendor/sherpa-onnx/lib", isDirectory: true))
        return dirs
    }

    private static func loadFirstAvailable() -> SupertonicRuntime? {
        for dir in candidateDirectories() {
            if let loaded = SupertonicRuntime(directory: dir) {
                return loaded
            }
        }
        return nil
    }
}

// MARK: - Supertonic ONNX inference engine

public final class SupertonicEngine: @unchecked Sendable {
    public let modelDirectory: URL
    private let queue = DispatchQueue(label: "app.ponte.supertonic", qos: .userInitiated)
    private let lock = NSLock()
    private var tts: OpaquePointer?
    private var runtime: SupertonicRuntime?

    public init(modelDirectory: URL) {
        self.modelDirectory = modelDirectory
    }

    deinit {
        let ptr = lock.withLock { () -> OpaquePointer? in
            let p = tts
            tts = nil
            return p
        }
        if let ptr, let runtime {
            runtime.destroyOfflineTts(ptr)
        }
    }

    public func preload() async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            queue.async { [self] in
                do {
                    _ = try ensureEngineOnQueue()
                    continuation.resume()
                } catch {
                    continuation.resume(throwing: error)
                }
            }
        }
    }

    public func synthesize(_ text: String, langTag: String, sid: Int, speed: Float, steps: Int) async throws -> AVAudioPCMBuffer {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<AVAudioPCMBuffer, Error>) in
            queue.async { [self] in
                do {
                    let (rt, engine) = try ensureEngineOnQueue()
                    let buffer = try renderOnQueue(runtime: rt, tts: engine, text: text,
                                                   langTag: langTag, sid: sid, speed: speed, steps: steps)
                    continuation.resume(returning: buffer)
                } catch {
                    continuation.resume(throwing: error)
                }
            }
        }
    }

    private func ensureEngineOnQueue() throws -> (SupertonicRuntime, OpaquePointer) {
        if let existing = lock.withLock({ tts }), let rt = lock.withLock({ runtime }) {
            return (rt, existing)
        }
        guard let rt = SupertonicRuntime.shared else {
            throw PonteSpeechError.synthesisFailed("библиотека sherpa-onnx недоступна")
        }
        for name in SupertonicModelStore.requiredFiles {
            let path = modelDirectory.appendingPathComponent(name).path
            guard FileManager.default.fileExists(atPath: path) else {
                throw PonteSpeechError.synthesisFailed("нет файла голосовой модели \(name)")
            }
        }

        var allocated: [UnsafeMutablePointer<CChar>] = []
        defer { allocated.forEach { free($0) } }
        func cstr(_ s: String) -> UnsafePointer<CChar> {
            let p = strdup(s)!
            allocated.append(p)
            return UnsafePointer(p)
        }

        var config = SherpaOnnxOfflineTtsConfig()
        config.model.num_threads = Int32(SpeechRules.supertonicThreads(perfCores: Self.performanceCoreCount()))
        config.model.debug = 0
        config.model.provider = cstr("cpu")
        config.model.supertonic.duration_predictor = cstr(modelDirectory.appendingPathComponent("duration_predictor.int8.onnx").path)
        config.model.supertonic.text_encoder = cstr(modelDirectory.appendingPathComponent("text_encoder.int8.onnx").path)
        config.model.supertonic.vector_estimator = cstr(modelDirectory.appendingPathComponent("vector_estimator.int8.onnx").path)
        config.model.supertonic.vocoder = cstr(modelDirectory.appendingPathComponent("vocoder.int8.onnx").path)
        config.model.supertonic.tts_json = cstr(modelDirectory.appendingPathComponent("tts.json").path)
        config.model.supertonic.unicode_indexer = cstr(modelDirectory.appendingPathComponent("unicode_indexer.bin").path)
        config.model.supertonic.voice_style = cstr(modelDirectory.appendingPathComponent("voice.bin").path)
        config.max_num_sentences = 1
        config.silence_scale = 0.2

        guard let created = withUnsafePointer(to: &config, { rt.createOfflineTts(UnsafeRawPointer($0)) }) else {
            throw PonteSpeechError.synthesisFailed("не удалось инициализировать Supertonic 3")
        }
        lock.withLock {
            self.runtime = rt
            self.tts = created
        }
        return (rt, created)
    }

    private func renderOnQueue(runtime: SupertonicRuntime, tts: OpaquePointer, text: String,
                               langTag: String, sid: Int, speed: Float, steps: Int) throws -> AVAudioPCMBuffer {
        var allocated: [UnsafeMutablePointer<CChar>] = []
        defer { allocated.forEach { free($0) } }
        func cstr(_ s: String) -> UnsafePointer<CChar> {
            let p = strdup(s)!
            allocated.append(p)
            return UnsafePointer(p)
        }

        var genConfig = SherpaOnnxGenerationConfig()
        genConfig.silence_scale = 0.2
        genConfig.speed = speed
        genConfig.sid = Int32(sid)
        genConfig.num_steps = Int32(steps)
        genConfig.extra = cstr("{\"lang\":\"\(langTag)\"}")

        guard let audioRawPtr = withUnsafePointer(to: &genConfig, {
            runtime.generateWithConfig(tts, cstr(text), UnsafeRawPointer($0), nil, nil)
        }) else {
            throw PonteSpeechError.synthesisFailed("нейросинтез вернул nil")
        }
        defer { runtime.destroyGeneratedAudio(audioRawPtr) }

        let generated = audioRawPtr.load(as: SherpaOnnxGeneratedAudio.self)
        let count = Int(generated.n)
        let sampleRate = Double(generated.sample_rate)
        guard count > 0, sampleRate > 0, let samples = generated.samples else {
            throw PonteSpeechError.synthesisFailed("нейросинтез вернул пустой буфер")
        }
        guard let format = AVAudioFormat(standardFormatWithSampleRate: sampleRate, channels: 1),
              let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(count)),
              let dst = buffer.floatChannelData?[0] else {
            throw PonteSpeechError.synthesisFailed("не удалось создать аудио-буфер")
        }
        buffer.frameLength = AVAudioFrameCount(count)
        memcpy(dst, samples, count * MemoryLayout<Float>.size)
        return buffer
    }

    private static func performanceCoreCount() -> Int {
        var count: Int32 = 0
        var size = MemoryLayout<Int32>.size
        if sysctlbyname("hw.perflevel0.physicalcpu", &count, &size, nil, 0) == 0, count > 0 {
            return Int(count)
        }
        return ProcessInfo.processInfo.activeProcessorCount
    }
}
