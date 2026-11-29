import AVFoundation
import Foundation
import os
import PonteCore

public final class PonteSpeechSynth: SpeechSynth, @unchecked Sendable {
    private struct NeuralEntry {
        let sid: Int
        let tag: String
        let title: String
    }

    private static let entries: [NeuralEntry] = [
        NeuralEntry(sid: 0, tag: "F1", title: "Supertonic F1 · женский (нейросеть)"),
        NeuralEntry(sid: 1, tag: "F2", title: "Supertonic F2 · женский (нейросеть)"),
        NeuralEntry(sid: 2, tag: "F3", title: "Supertonic F3 · мягкий женский (нейросеть)"),
        NeuralEntry(sid: 3, tag: "F4", title: "Supertonic F4 · женский (нейросеть)"),
        NeuralEntry(sid: 4, tag: "F5", title: "Supertonic F5 · женский (нейросеть)"),
        NeuralEntry(sid: 5, tag: "M1", title: "Supertonic M1 · тёплый мужской (нейросеть)"),
        NeuralEntry(sid: 6, tag: "M2", title: "Supertonic M2 · мужской (нейросеть)"),
        NeuralEntry(sid: 7, tag: "M3", title: "Supertonic M3 · бархатный мужской (нейросеть)"),
        NeuralEntry(sid: 8, tag: "M4", title: "Supertonic M4 · мужской (нейросеть)"),
        NeuralEntry(sid: 9, tag: "M5", title: "Supertonic M5 · мужской (нейросеть)"),
    ]

    private static let logger = Logger(subsystem: "app.ponte.translator", category: "speech-synth")

    public var voiceIdentifiers: [Lang: String] {
        get { lock.withLock { _voiceIdentifiers } }
        set {
            lock.withLock { _voiceIdentifiers = newValue }
            systemSynth.voiceIdentifiers = filteredSystemIdentifiers(newValue)
        }
    }

    public var rate: Float? {
        get { lock.withLock { _rate } }
        set {
            lock.withLock { _rate = newValue }
            systemSynth.rate = newValue
        }
    }

    public var isNeuralReady: Bool {
        store.isInstalled && SupertonicRuntime.isAvailable
    }

    public let store: SupertonicModelStore
    private let engine: SupertonicEngine
    private let systemSynth: SystemSpeechSynth
    private let lock = NSLock()
    private var _voiceIdentifiers: [Lang: String]
    private var _rate: Float?

    public init(voiceIdentifiers: [Lang: String] = [:],
                store: SupertonicModelStore = SupertonicModelStore(),
                engine: SupertonicEngine? = nil) {
        self.store = store
        self.engine = engine ?? SupertonicEngine(modelDirectory: store.directory)
        self._voiceIdentifiers = voiceIdentifiers
        self.systemSynth = SystemSpeechSynth(voiceIdentifiers: [:])
        self.systemSynth.voiceIdentifiers = filteredSystemIdentifiers(voiceIdentifiers)
    }

    public static func neuralVoices(for lang: Lang) -> [SpeechVoice] {
        let raw = entries.map { entry -> (SpeechVoice, Int) in
            let id = "ai.ponte.supertonic.\(entry.tag)"
            let gender = SpeechRules.neuralGender(sid: entry.sid)
            let voice = SpeechVoice(id: id, name: entry.title, quality: .neural, language: lang.rawValue, gender: gender)
            let key = SpeechRules.voiceRankKey(qualityCode: SpeechRules.qualityNeural,
                                               isNovelty: false,
                                               preferredIndex: SpeechRules.supertonicPreferredIndex(sid: entry.sid))
            return (voice, key)
        }
        return raw.sorted { a, b in
            let nameOrder = a.0.name == b.0.name ? 0 : (a.0.name < b.0.name ? -1 : 1)
            let idOrder = a.0.id == b.0.id ? 0 : (a.0.id < b.0.id ? -1 : 1)
            return SpeechRules.voiceBefore(keyA: a.1, keyB: b.1, nameOrder: nameOrder, idOrder: idOrder)
        }.map(\.0)
    }

    public static func voices(for lang: Lang, neuralReady: Bool) -> [SpeechVoice] {
        let system = SystemSpeechSynth.voices(for: lang)
        guard neuralReady else { return system }
        return neuralVoices(for: lang) + system
    }

    public func activeVoiceSummary(for lang: Lang) -> (name: String, id: String, neural: Bool) {
        let saved = voiceIdentifiers[lang] ?? ""
        let savedSid = SpeechRules.supertonicSid(identifierUTF8: Array(saved.utf8))
        if SpeechRules.useNeuralVoice(neuralReady: isNeuralReady, savedEmpty: saved.isEmpty, savedIsNeural: savedSid >= 0) {
            let sid = savedSid >= 0 ? savedSid : SpeechRules.supertonicDefaultFemaleSid
            if let entry = Self.entries.first(where: { $0.sid == sid }) {
                return (entry.title, "ai.ponte.supertonic.\(entry.tag)", true)
            }
        }
        let sysVoice = systemVoiceForFallback(lang: lang, saved: saved, savedSid: savedSid)
        return (sysVoice?.name ?? lang.rawValue, sysVoice?.identifier ?? lang.rawValue, false)
    }

    public func preloadNeuralEngine() async throws {
        guard isNeuralReady else { return }
        try await engine.preload()
    }

    public func synthesize(_ text: String, lang: Lang) async throws -> [AVAudioPCMBuffer] {
        try await synthesize(text, lang: lang, ratePercent: SpeechRules.percentNormal)
    }

    public func synthesize(_ text: String, lang: Lang, ratePercent: Int32) async throws -> [AVAudioPCMBuffer] {
        let phrase = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !phrase.isEmpty else { return [] }

        let (mapSnapshot, currentRate) = lock.withLock { (_voiceIdentifiers, _rate) }
        let saved = mapSnapshot[lang] ?? ""
        let savedSid = SpeechRules.supertonicSid(identifierUTF8: Array(saved.utf8))
        let neuralReady = isNeuralReady

        if SpeechRules.useNeuralVoice(neuralReady: neuralReady, savedEmpty: saved.isEmpty, savedIsNeural: savedSid >= 0) {
            let sid = savedSid >= 0 ? savedSid : SpeechRules.supertonicDefaultFemaleSid
            let baseMilli = SpeechRules.baseRateMilli(rate: currentRate)
            let speedMilli = SpeechRules.supertonicSpeedMilli(ratePercent: Int(ratePercent), baseRateMilli: baseMilli)
            let speed = Float(speedMilli) / 1000.0
            let langTag = Self.supertonicLangTag(lang)
            let pieces = SystemSpeechSynth.chunks(phrase)
            do {
                var buffers: [AVAudioPCMBuffer] = []
                for piece in pieces {
                    let buf = try await engine.synthesize(piece, langTag: langTag, sid: sid,
                                                          speed: speed, steps: SpeechRules.supertonicSteps)
                    buffers.append(buf)
                }
                if !buffers.isEmpty {
                    return buffers
                }
            } catch {
                Self.logger.warning("Supertonic synthesis failed (\(lang.rawValue, privacy: .public)): \(error.localizedDescription, privacy: .public); falling back to SystemSpeechSynth")
            }
        }

        if savedSid >= 0 {
            let fallbackMap = systemIdentifiersMatchingGender(sid: savedSid, lang: lang, base: mapSnapshot)
            let fallbackSynth = SystemSpeechSynth(voiceIdentifiers: fallbackMap)
            fallbackSynth.rate = currentRate
            return try await fallbackSynth.synthesize(phrase, lang: lang, ratePercent: ratePercent)
        }
        return try await systemSynth.synthesize(phrase, lang: lang, ratePercent: ratePercent)
    }

    private static func supertonicLangTag(_ lang: Lang) -> String {
        switch lang {
        case .enUS: return "en"
        case .ru: return "ru"
        case .ptBR: return "pt"
        }
    }

    private func filteredSystemIdentifiers(_ map: [Lang: String]) -> [Lang: String] {
        var result: [Lang: String] = [:]
        for (lang, id) in map {
            let sid = SpeechRules.supertonicSid(identifierUTF8: Array(id.utf8))
            if sid >= 0 {
                let targetGender = SpeechRules.neuralGender(sid: sid)
                let sysVoices = SystemSpeechSynth.voices(for: lang)
                let idx = SpeechRules.pickGender(genders: sysVoices.map(\.gender), want: targetGender)
                if idx >= 0 {
                    result[lang] = sysVoices[idx].id
                } else if let first = sysVoices.first {
                    result[lang] = first.id
                }
            } else {
                result[lang] = id
            }
        }
        return result
    }

    private func systemIdentifiersMatchingGender(sid: Int, lang: Lang, base: [Lang: String]) -> [Lang: String] {
        var mapped = filteredSystemIdentifiers(base)
        if mapped[lang] == nil {
            let targetGender = SpeechRules.neuralGender(sid: sid)
            let sysVoices = SystemSpeechSynth.voices(for: lang)
            let idx = SpeechRules.pickGender(genders: sysVoices.map(\.gender), want: targetGender)
            if idx >= 0 {
                mapped[lang] = sysVoices[idx].id
            } else if let first = sysVoices.first {
                mapped[lang] = first.id
            }
        }
        return mapped
    }

    private func systemVoiceForFallback(lang: Lang, saved: String, savedSid: Int) -> AVSpeechSynthesisVoice? {
        if savedSid >= 0 {
            let mapped = systemIdentifiersMatchingGender(sid: savedSid, lang: lang, base: voiceIdentifiers)
            let tmp = SystemSpeechSynth(voiceIdentifiers: mapped)
            return tmp.voice(for: lang)
        }
        return systemSynth.voice(for: lang)
    }
}
