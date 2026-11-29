// Test oracle, owned by the t27 agent. The Swift SpeechRules as it was before its bodies called the C generated from Specs/*.t27.
// Kept verbatim (only renamed) as the reference the differential tests compare the C-backed
// facade with, function by function, bit for bit.

// Owned by the speech agent. See SPEC.md.
//
// SpeechRulesLegacy — every pure decision of PonteSpeech, in one place.
//
// The decisions are specified in t27 (Specs/*.t27) and compiled to C. At integration the bodies
// below are replaced by calls into the generated C; these Swift versions stay as test oracles.
// Rules for this file:
//   - plain static functions and constants; inputs and outputs are integers, Bools or UTF-8 byte arrays;
//   - times are integer milliseconds; audio level is RMS × 100 000 (0…100 000); text is UTF-8 bytes;
//   - no Russian or Portuguese text here; prompts and JSON stay in Swift;
//   - deterministic: no clocks, no randomness, no globals that change.
// Integer ranges: products below fit in 64-bit (t27: use i64 for levels × durations).

import AVFoundation

enum SpeechRulesLegacy {

    // MARK: - Voice activity (level meter)

    /// Level meter window. The transcriber meters audio in windows of this length.
    static let meterWindowMs = 20
    /// RMS 0.01 (about −40 dBFS) in level units (RMS × 100 000).
    static let voiceThresholdLevel = 1_000
    /// Effective threshold = max(voiceThresholdLevel, floor × 5 / 2).
    static let noiseFloorFactorNumerator = 5
    static let noiseFloorFactorDenominator = 2
    /// The noise floor rises toward louder windows with this time constant.
    static let noiseFloorRiseMs = 60_000
    /// Silences shorter than this do not split voice segments (gaps inside words).
    static let minRecordedPauseMs = 60

    /// Voice threshold for a noise floor given in milli-levels (level × 1000).
    static func effectiveThreshold(floorMilli: Int) -> Int {
        max(voiceThresholdLevel, floorMilli * noiseFloorFactorNumerator / (noiseFloorFactorDenominator * 1000))
    }

    /// True when a meter window of `level` is voice.
    static func isVoice(level: Int, floorMilli: Int) -> Bool {
        level >= effectiveThreshold(floorMilli: floorMilli)
    }

    /// Next noise floor (milli-levels): drops at once to a quieter window, rises slowly toward a louder one.
    static func nextNoiseFloor(floorMilli: Int, hasFloor: Bool, level: Int, durationMs: Int) -> Int {
        let target = level * 1000
        if !hasFloor || target < floorMilli { return target }
        let d = min(max(durationMs, 0), noiseFloorRiseMs)
        return floorMilli + (target - floorMilli) * d / noiseFloorRiseMs
    }

    // MARK: - Phrase finalization

    /// Silence that ends a phrase. Speech has shorter pauses inside sentences.
    static let endOfPhrasePauseMs = 600
    /// Audio kept after the voice stops, so the last word is not clipped.
    static let trailingMarginMs = 150
    /// Speech longer than this is cut at the next suitable pause.
    static let maxPhraseMs = 6_000
    /// A pause this long inside a long monologue is a cut point (clause and sentence pauses).
    static let minPauseMs = 150
    /// A gap between words this long counts after sentence-ending punctuation, or after `hardLimitMs`.
    static let shortPauseMs = 80
    /// After this much speech any short pause is a cut point.
    static let hardLimitMs = 9_000
    /// After this much speech the phrase is cut at once, even inside a word.
    static let absoluteLimitMs = 12_000
    /// Two cuts must be at least this far apart.
    static let minCutSpacingMs = 100
    /// No audio for this long in the middle of a phrase: finalize what was heard.
    static let stallTimeoutMs = 1_000
    /// How often the transcriber's watchdog checks for a stalled source.
    static let watchdogPeriodMs = 250
    /// Silence fed to the analyzer after a stall cut. SpeechAnalyzer finalizes only once it has
    /// audio past the cut (measured 2026-10-11: with nothing after it, the final waited for `finish()`).
    static let stallFlushSilenceMs = 500

    /// `finalizeAction` results.
    static let actionWait = 0
    /// The speaker stopped: silent for `endOfPhrasePauseMs`.
    static let actionEndOfPhrase = 1
    /// Long monologue, cut in a pause.
    static let actionMonologuePause = 2
    /// Monologue past `absoluteLimitMs` without any pause: cut now.
    static let actionMonologueForced = 3

    /// `finalizeAction` flags.
    /// There is something to finalize: volatile text, or voice the analyzer has not reported yet.
    static let flagHasContent = 1
    /// The stream is closing; the analyzer finalizes by itself.
    static let flagFinishing = 2
    /// Ponte's own cuts are switched off (diagnostics: the analyzer alone decides).
    static let flagCutsDisabled = 4

    /// `punctuationCode` results.
    static let punctuationNone = 0
    static let punctuationClause = 1
    static let punctuationSentence = 2

    /// Should the transcriber ask SpeechAnalyzer to finalize now?
    ///
    /// Measured on this Mac: `SpeechAnalyzer.finalize(through:)` finalizes everything it has
    /// received, so a cut always happens at "now"; it must happen while the speaker is in a pause.
    /// - Parameters:
    ///   - pauseMs: length of the current silence, 0 while someone speaks (or if the silence began
    ///     before this phrase's speech).
    ///   - speechMs: speech in this phrase: from its first voice to the start of the current silence,
    ///     or to now while speaking.
    ///   - punctuation: `punctuationCode` of the volatile text.
    ///   - lastCutAgoMs: time since the last requested cut (`Int.max` if none).
    ///   - phraseAgeMs: time since the current phrase began (end of the previous final).
    ///   - flags: `flagHasContent` | `flagFinishing` | `flagCutsDisabled`.
    /// - Returns: `actionWait`, `actionEndOfPhrase`, `actionMonologuePause` or `actionMonologueForced`.
    static func finalizeAction(pauseMs: Int, speechMs: Int, punctuation: Int, lastCutAgoMs: Int,
                                      phraseAgeMs: Int, flags: Int) -> Int {
        guard flags & flagHasContent != 0, flags & flagFinishing == 0, flags & flagCutsDisabled == 0 else {
            return actionWait
        }
        var action = actionWait
        if pauseMs <= 0 {
            if speechMs >= absoluteLimitMs { action = actionMonologueForced }
        } else if pauseMs >= endOfPhrasePauseMs {
            action = actionEndOfPhrase
        } else if speechMs >= maxPhraseMs {
            if pauseMs >= minPauseMs {
                action = actionMonologuePause
            } else if pauseMs >= shortPauseMs && (punctuation == punctuationSentence || speechMs >= hardLimitMs) {
                action = actionMonologuePause
            }
        }
        guard action != actionWait else { return actionWait }
        let backoff = cutBackoffMs(action: action, pauseMs: pauseMs)
        guard phraseAgeMs > backoff, lastCutAgoMs - backoff > minCutSpacingMs else { return actionWait }
        return action
    }

    /// How far before "now" the cut lies: just after the voice stopped (plus `trailingMarginMs`).
    static func cutBackoffMs(action: Int, pauseMs: Int) -> Int {
        if action == actionEndOfPhrase || action == actionMonologuePause {
            return max(0, pauseMs - trailingMarginMs)
        }
        return 0
    }

    // MARK: - Text classification (UTF-8 bytes)

    static func isSpace(_ b: UInt8) -> Bool { b == 0x20 || b == 0x09 || b == 0x0A || b == 0x0D }

    /// Punctuation at the end of the text, ignoring trailing spaces and closing quotes or brackets.
    /// Sentence: `.` `!` `?` `…`. Clause: `,` `;` `:` `—` `–`.
    static func punctuationCode(utf8: [UInt8]) -> Int {
        var end = utf8.count
        while end > 0 {
            let b = utf8[end - 1]
            if isSpace(b) || b == 0x22 || b == 0x27 || b == 0x29 { end -= 1; continue }       // space " ' )
            if end >= 2, utf8[end - 2] == 0xC2, b == 0xBB { end -= 2; continue }               // »
            if end >= 3, utf8[end - 3] == 0xE2, utf8[end - 2] == 0x80, b == 0x9D { end -= 3; continue } // ”
            break
        }
        guard end > 0 else { return punctuationNone }
        let b = utf8[end - 1]
        if b == 0x2E || b == 0x21 || b == 0x3F { return punctuationSentence }
        if b == 0x2C || b == 0x3B || b == 0x3A { return punctuationClause }
        if end >= 3, utf8[end - 3] == 0xE2, utf8[end - 2] == 0x80 {
            if b == 0xA6 { return punctuationSentence }                 // …
            if b == 0x94 || b == 0x93 { return punctuationClause }      // — –
        }
        return punctuationNone
    }

    /// Words separated by ASCII whitespace.
    static func wordCount(utf8: [UInt8]) -> Int {
        var count = 0
        var inWord = false
        for b in utf8 {
            if isSpace(b) {
                inWord = false
            } else if !inWord {
                inWord = true
                count += 1
            }
        }
        return count
    }

    /// Shorter text is never a phrase.
    static let minPhraseBytes = 2

    /// At least `minPhraseBytes` and one letter or digit: ASCII alphanumerics, or any UTF-8 character
    /// from U+00C0 up except General Punctuation (U+2000–U+206F).
    static func hasSpeechContent(utf8: [UInt8]) -> Bool {
        guard utf8.count >= minPhraseBytes else { return false }
        var i = 0
        while i < utf8.count {
            let b = utf8[i]
            if b < 0x80 {
                if (b >= 0x30 && b <= 0x39) || (b >= 0x41 && b <= 0x5A) || (b >= 0x61 && b <= 0x7A) { return true }
                i += 1
            } else if b == 0xC2 {
                i += 2                                                   // U+0080–U+00BF: symbols, « » NBSP
            } else if b == 0xE2, i + 1 < utf8.count, utf8[i + 1] == 0x80 || utf8[i + 1] == 0x81 {
                i += 3                                                   // General Punctuation
            } else if b >= 0xC3 {
                return true                                              // letters: Latin-1 accented, Cyrillic…
            } else {
                i += 1                                                   // continuation byte
            }
        }
        return false
    }

    /// The recognizer sometimes "hears" a few words in silence. Up to this many words…
    static let hallucinationMaxWords = 3
    /// …over less than this much metered voice are dropped.
    static let hallucinationMinVoiceMs = 100

    /// `phraseAction` results.
    static let phraseKeep = 0
    static let phraseDropHallucination = 1
    static let phraseDropNoContent = 2

    /// Keep or drop a recognized phrase (partial or final), given its text and the voice
    /// the level meter measured inside its audio range.
    static func phraseAction(utf8: [UInt8], voiceMs: Int) -> Int {
        guard hasSpeechContent(utf8: utf8) else { return phraseDropNoContent }
        if voiceMs < hallucinationMinVoiceMs && wordCount(utf8: utf8) <= hallucinationMaxWords {
            return phraseDropHallucination
        }
        return phraseKeep
    }

    // MARK: - Cutting long text (UTF-8 byte index)

    /// Long finals are split into pieces of at most this many bytes for synthesis (first audio sooner).
    static let speechChunkMaxBytes = 200
    /// A piece is never shorter than this.
    static let speechChunkMinBytes = 24

    /// Where to cut a long text: a UTF-8 byte index in `minBytes…maxBytes` (the head is `utf8[0..<index]`).
    ///
    /// Text that fits returns `utf8.count`. Otherwise the last sentence end (`.` `!` `?` `…` followed by
    /// a space), else the last clause end (`,` `;` `:` `—` `–` followed by a space), else the last space,
    /// else `maxBytes` moved back to a character boundary. Never splits a UTF-8 character.
    ///
    /// SpeechAnalyzer cannot finalize at a past time (see `finalizeAction`), so the transcriber does
    /// not use this to cut recognition; it splits final text for synthesis and display.
    static func cutByteIndex(utf8: [UInt8], maxBytes: Int, minBytes: Int) -> Int {
        let n = utf8.count
        guard n > maxBytes, maxBytes > 0 else { return n }
        func followedBySpace(_ end: Int) -> Bool { end == n || isSpace(utf8[end]) }
        var sentence = 0, clause = 0, space = 0
        var i = 0
        while i < maxBytes {
            let b = utf8[i]
            var end = 0, kind = 0
            if b == 0x2E || b == 0x21 || b == 0x3F {
                end = i + 1; kind = 2
            } else if b == 0x2C || b == 0x3B || b == 0x3A {
                end = i + 1; kind = 1
            } else if b == 0xE2, i + 2 < n, utf8[i + 1] == 0x80 {
                let c = utf8[i + 2]
                if c == 0xA6 { end = i + 3; kind = 2 } else if c == 0x94 || c == 0x93 { end = i + 3; kind = 1 }
            }
            if kind > 0, end <= maxBytes, end >= minBytes, followedBySpace(end) {
                if kind == 2 { sentence = end } else { clause = end }
            }
            if isSpace(b), i >= minBytes { space = i }
            i += 1
        }
        if sentence > 0 { return sentence }
        if clause > 0 { return clause }
        if space > 0 { return space }
        var j = maxBytes
        while j > 0 && (utf8[j] & 0xC0) == 0x80 { j -= 1 }
        return j > 0 ? j : maxBytes
    }

    // MARK: - Translation context

    /// At most this many previous phrases go into the Claude prompt…
    static let contextMaxPhrases = 4
    /// …and at most this many bytes of them.
    static let contextMaxBytes = 600

    /// How many of the newest previous phrases to send as context.
    /// - Parameter byteLengths: UTF-8 lengths of the previous phrases, oldest first.
    static func contextCount(byteLengths: [Int]) -> Int {
        var count = 0
        var total = 0
        for length in byteLengths.reversed() {
            guard count < contextMaxPhrases, total + length <= contextMaxBytes else { break }
            total += length
            count += 1
        }
        return count
    }

    // MARK: - Translator choice and fallback

    static let engineNone = 0
    static let engineApple = 1
    static let engineClaude = 2

    /// Translation error codes (`errorCode…`).
    static let errorTimeout = 1
    static let errorNetwork = 2
    static let errorOverloaded = 3       // HTTP 429, 5xx
    static let errorRejected = 4         // other HTTP 4xx: key, request
    static let errorAssetsMissing = 5    // Apple language pack not downloaded
    static let errorUnsupported = 6
    static let errorRefused = 7          // Claude stop_reason "refusal"
    static let errorEmpty = 8
    static let errorOther = 9

    /// Attempts per phrase, all engines together.
    static let maxTranslationAttempts = 2

    /// `retryAction` results.
    static let retryGiveUp = 0
    static let retrySame = 1
    static let retrySwitch = 2

    /// The engine to try first.
    static func primaryEngine(preferred: Int, appleReady: Bool, claudeAvailable: Bool) -> Int {
        if preferred == engineClaude && claudeAvailable { return engineClaude }
        if appleReady { return engineApple }
        if claudeAvailable { return engineClaude }
        return engineNone
    }

    /// The other engine, if it can be used.
    static func fallbackEngine(failed: Int, appleReady: Bool, claudeAvailable: Bool) -> Int {
        if failed == engineClaude && appleReady { return engineApple }
        if failed == engineApple && claudeAvailable { return engineClaude }
        return engineNone
    }

    /// Per-attempt time limit. On-device translation takes about 0.1–0.3 s once warm.
    static func translationTimeoutMs(engine: Int) -> Int {
        switch engine {
        case engineApple: return 3_000
        case engineClaude: return 5_000
        default: return 0
        }
    }

    /// Error code for an HTTP status from the Claude API (0 = no response).
    static func errorCode(httpStatus: Int) -> Int {
        if httpStatus == 0 { return errorNetwork }
        if httpStatus == 429 || httpStatus >= 500 { return errorOverloaded }
        if httpStatus >= 400 { return errorRejected }
        return errorOther
    }

    /// After a failed attempt (`attempt` is 0-based): give up, retry the same engine, or switch.
    /// - Parameter fallback: `fallbackEngine` for the failed engine.
    static func retryAction(errorCode: Int, attempt: Int, fallback: Int) -> Int {
        guard attempt + 1 < maxTranslationAttempts else { return retryGiveUp }
        if fallback != engineNone { return retrySwitch }
        switch errorCode {
        case errorTimeout, errorNetwork, errorOverloaded, errorEmpty, errorOther:
            return retrySame
        default:
            return retryGiveUp
        }
    }

    // MARK: - Claude request shape

    /// Model id, ASCII bytes of "claude-haiku-5-5".
    static func claudeModelID() -> [UInt8] {
        [0x63, 0x6C, 0x61, 0x75, 0x64, 0x65, 0x2D, 0x68, 0x61, 0x69, 0x6B, 0x75, 0x2D, 0x35, 0x2D, 0x35]
    }

    /// API version header, ASCII bytes of "2023-06-01".
    static func anthropicVersion() -> [UInt8] {
        [0x32, 0x30, 0x32, 0x33, 0x2D, 0x30, 0x36, 0x2D, 0x30, 0x31]
    }

    /// Room for adaptive thinking plus a one-phrase answer.
    static let claudeMaxTokens = 1_024
    /// Effort codes: 0 low, 1 medium, 2 high. Low keeps the latency down.
    static let claudeEffortCode = 0
    /// URLRequest timeout; the router's per-attempt limit (`translationTimeoutMs`) is shorter.
    static let claudeRequestTimeoutMs = 20_000

    // MARK: - Voices

    /// Quality codes, also AVSpeechSynthesisVoiceQuality raw values.
    static let qualityCompact = 1
    static let qualityEnhanced = 2
    static let qualityPremium = 3
    static let qualityNeural = 4

    /// AVSpeechSynthesisVoiceQuality raw value → quality code (unknown → compact).
    static func voiceQualityCode(avQualityRaw: Int) -> Int {
        (qualityCompact...qualityPremium).contains(avQualityRaw) ? avQualityRaw : qualityCompact
    }

    /// Novelty voices (Eddy, Flo, Reed…: "com.apple.eloquence.*") and the old
    /// "com.apple.speech.synthesis.voice.*" voices rank below regular voices.
    static func isNoveltyVoice(identifierUTF8 id: [UInt8]) -> Bool {
        let eloquence: [UInt8] = Array(".eloquence.".utf8)
        let legacy: [UInt8] = Array(".speech.synthesis.voice.".utf8)
        return contains(id, eloquence) || contains(id, legacy)
    }

    static func contains(_ haystack: [UInt8], _ needle: [UInt8]) -> Bool {
        guard !needle.isEmpty, haystack.count >= needle.count else { return false }
        for start in 0...(haystack.count - needle.count) where haystack[start] == needle[0] {
            if Array(haystack[start..<(start + needle.count)]) == needle { return true }
        }
        return false
    }

    /// Sort key, larger is better: quality first, then regular before novelty, then the position of the
    /// voice name in the preferred list for the language (`preferredIndex`, −1 if absent).
    /// Ties are broken in Swift by name, then identifier.
    static func voiceRankKey(qualityCode: Int, isNovelty: Bool, preferredIndex: Int) -> Int {
        let preferred = preferredIndex >= 0 ? 100 - min(preferredIndex, 99) : 0
        return qualityCode * 10_000 + (isNovelty ? 0 : 1_000) + preferred
    }

    /// The female/male switch (voice_rules: vo_pick_gender, vo_switch_gender).
    static func pickGender(genders: [Int], want: Int) -> Int {
        let n = min(genders.count, 64)
        for i in 0..<max(n, 0) where genders[i] == want { return i }
        return -1
    }

    static func switchGender(_ gender: Int) -> Int { gender == 1 ? 1 : 2 }

    static func effectiveGender(gender: Int, identifierUTF8 id: [UInt8]) -> Int {
        if gender == 1 || gender == 2 { return gender }
        let n = Array(id.prefix(1024))
        for mark in [".Felipe", ".Eddy", ".Reed", ".Rocko", ".Grandpa"] where n.count >= mark.utf8.count {
            if Array(n.suffix(mark.utf8.count)) == Array(mark.utf8) { return 1 }
        }
        return 0
    }

    // MARK: - Synthesis

    /// Rendering time limit for a phrase of `textBytes` UTF-8 bytes (a safety net: the synthesizer
    /// sometimes never signals the end).
    static func synthesisTimeoutMs(textBytes: Int) -> Int {
        min(60_000, max(5_000, 5_000 + 50 * textBytes))
    }

    /// After `didFinish`, wait this long for a late buffer before completing.
    static let synthesisEndGraceMs = 200

    // MARK: - Speaking rate

    /// `AVSpeechUtteranceDefaultSpeechRate` (0.5) in thousandths.
    static let defaultUtteranceRateMilli = 500
    /// Rate change, in thousandths of AVSpeechUtterance.rate, per 10 % of speaking speed.
    /// Measured on this Mac 2026-10-11 (Luciana pt-BR and Milena ru, same phrase at rates
    /// 0.50…0.55): +0.01 of rate ≈ +5.8 % of speed, and the engine works in steps of 0.005.
    static let utteranceRateMilliPer10Percent = 17

    /// AVSpeechUtterance.rate × 1000 for speaking at `ratePercent` of normal speed, starting from
    /// `baseRateMilli` (the voice's normal rate, `defaultUtteranceRateMilli` unless the user set one):
    /// base + (ratePercent − 100) × 17 / 10, integer division truncating toward zero,
    /// clamped to 0…1000. 100 → base; 110 → base + 17; 120 → base + 34; 130 → base + 51.
    static func utteranceRateMilli(ratePercent: Int, baseRateMilli: Int) -> Int {
        let rate = baseRateMilli + (ratePercent - 100) * utteranceRateMilliPer10Percent / 10
        return min(1000, max(0, rate))
    }
}

// MARK: - Decisions extracted unchanged from the rest of PonteSpeech before they moved to t27 (2026-10-11)

extension SpeechRulesLegacy {
    /// AppleTranscriber.prepare / makeModule: `switch language { case .ptBR: speech; case .ru: dictation }`.
    /// Language codes 0 pt-BR, 1 ru; module codes 0 SpeechTranscriber, 1 DictationTranscriber.
    static func transcriberKind(language: Int) -> Int { language == 1 ? 1 : 0 }

    /// AppleTranscriber: `fastResults = true`, `ownCutsEnabled = true`.
    static let fastResultsDefault = true
    static let ownCutsDefault = true

    /// AppleTranscriber.ms.
    static func millis(_ seconds: Double) -> Int { Int((seconds * 1000).rounded()) }

    /// VoiceActivity.level.
    static func level(rms: Float) -> Int { Int((Double(rms) * 100_000).rounded()) }

    /// AppleTranscriber.feed / finalizeIfStalled.
    static func meterWindowFrames(sampleRate rate: Double) -> Int { max(1, Int(rate) * meterWindowMs / 1000) }
    static func stallSilenceFrames(sampleRate rate: Double) -> Int { max(1, Int(rate) * stallFlushSilenceMs / 1000) }

    /// AppleTranscriber.feed: `arrivals.count > 2400`, `$0.audioEnd > end - 120`.
    static func trimsArrivals(count: Int) -> Bool { count > 2400 }
    static func keepsArrival(audioEnd: Double, end: Double) -> Bool { audioEnd > end - 120 }
    /// AppleTranscriber.arrivalTime: `$0.audioEnd >= t - 0.0005`.
    static func arrivalCovers(audioEnd: Double, t: Double) -> Bool { audioEnd >= t - 0.0005 }

    /// AppleTranscriber.cutDecision: start, pause and speech of the phrase.
    static func measure(now: Double, phraseStart: Double, voiceStart: Double?, silence: Double?)
        -> (start: Double, pause: Double, speech: Double) {
        let start = max(phraseStart, voiceStart ?? phraseStart)
        var pause = 0.0
        var speech = now - start
        if let silence {
            if silence > start {
                pause = now - silence
                speech = silence - start
            } else {
                speech = 0   // silent since before this phrase's speech
            }
        }
        return (start, pause, speech)
    }

    static func finalizeFlags(hasVolatileText: Bool, lastVoiceEnd: Double, phraseStart: Double,
                              finishing: Bool, cutsEnabled: Bool) -> Int {
        var flags = 0
        if hasVolatileText || lastVoiceEnd > phraseStart + 0.05 { flags |= flagHasContent }
        if finishing { flags |= flagFinishing }
        if !cutsEnabled { flags |= flagCutsDisabled }
        return flags
    }

    static func lastCutAgoMs(now: Double, lastCut: Double?) -> Int { lastCut.map { millis(now - $0) } ?? Int.max }

    static func cutTime(now: Double, action: Int, pauseMs: Int) -> Double {
        now - Double(cutBackoffMs(action: action, pauseMs: pauseMs)) / 1000
    }

    /// AppleTranscriber.finalizeIfStalled.
    static func stallCut(finishing: Bool, cutsEnabled: Bool, hasVolatileText: Bool, msSinceAppend: Int?,
                         msFedSinceCut: Int?) -> Bool {
        guard !finishing, cutsEnabled, hasVolatileText, let since = msSinceAppend, since > stallTimeoutMs else { return false }
        if let fedSince = msFedSinceCut, fedSince <= minCutSpacingMs { return false }
        return true
    }

    /// AppleTranscriber.handle.
    static func cutInPhrase(lastCut: Double?, phraseStart: Double) -> Bool { lastCut.map { $0 > phraseStart } ?? false }

    /// 0 none, 1 final, 2 discard (the empty final).
    static func finalEvent(keep: Bool, partialShown: Bool) -> Int {
        if keep { return 1 }
        if partialShown { return 2 }
        return 0
    }

    static func partialEvent(keep: Bool, changed: Bool) -> Bool { keep && changed }

    static func advancePhraseStart(_ phraseStart: Double, to t: Double) -> Double {
        var p = phraseStart
        if t.isFinite { p = max(p, t) }
        return p
    }

    /// AppleTranscriber.recordTiming.
    static func timing(firstWordStart: Double?, lastWord: (start: Double, end: Double)?, rangeEnd: Double,
                       phraseStart: Double, lastVoiceEnd: Double) -> (start: Double, end: Double) {
        var audioEnd = lastWord?.end ?? rangeEnd
        let audioStart = firstWordStart ?? phraseStart
        let lastWordStart = lastWord?.start ?? audioStart
        if audioEnd > lastVoiceEnd && lastVoiceEnd > lastWordStart { audioEnd = lastVoiceEnd }
        return (audioStart, audioEnd)
    }

    static func trimsTimings(count: Int) -> Bool { count > 200 }

    /// AppleTranscriber.voiceDuration / tokens.
    static func rangeMeasurable(start: Double, end: Double) -> Bool { start.isFinite && end.isFinite && end > start }
    static func timedWord(start: Double, end: Double, wordBytes: Int) -> Bool { start.isFinite && end.isFinite && wordBytes > 0 }

    /// VoiceActivity.add, as a state change of (silenceStart, voiceStart) plus the closed segment.
    static func activity(voice: Bool, silenceStart: Double?, voiceStart: Double?, start: Double)
        -> (silenceStart: Double?, voiceStart: Double?, closed: ClosedRange<Double>?) {
        var silence = silenceStart
        var voiceAt = voiceStart
        var closed: ClosedRange<Double>?
        if voice {
            if let s = silence {
                if let v = voiceAt, Int(((start - s) * 1000).rounded()) >= minRecordedPauseMs {
                    closed = v...s
                    voiceAt = start
                }
                silence = nil
            }
            if voiceAt == nil { voiceAt = start }
        } else if silence == nil {
            silence = start
        }
        return (silence, voiceAt, closed)
    }

    static func segmentsToDrop(count: Int) -> Int { count > 256 ? count - 256 : 0 }

    static func openSegmentEnd(voiceStart v: Double, silenceStart: Double?, lastEnd: Double) -> Double {
        max(v, silenceStart ?? lastEnd)
    }

    static func overlapSeconds(lower: Double, upper: Double, rangeLower: Double, rangeUpper: Double) -> Double {
        max(0, min(upper, rangeUpper) - max(lower, rangeLower))
    }

    /// AudioConversion.convert / flush / rms.
    static func conversionCapacity(frames: Int, fromRate: Double, toRate: Double) -> Int {
        let ratio = toRate / fromRate
        return Int(AVAudioFrameCount((Double(frames) * ratio).rounded(.up)) + 256)
    }
    static let flushFrames = 4096
    /// AVAudioConverterInputStatus raw values: `fed ? .noDataNow : .haveData`; flush: `.endOfStream`.
    static func converterInput(fed: Bool, final: Bool) -> Int {
        if fed { return final ? AVAudioConverterInputStatus.endOfStream.rawValue : AVAudioConverterInputStatus.noDataNow.rawValue }
        return AVAudioConverterInputStatus.haveData.rawValue
    }
    static func windowCount(from: Int, count: Int?, frameLength: Int) -> Int {
        let n = min(count ?? frameLength, frameLength - from)
        guard n > 0, from >= 0 else { return 0 }
        return n
    }
    static func int16ToFloat(_ v: Int16) -> Float { Float(v) / 32768 }
    static func int32ToFloat(_ v: Int32) -> Float { Float(v) / 2147483648 }
    static func rms(_ samples: [Float]) -> Float {
        var sum: Float = 0
        for v in samples { sum += v * v }
        return (sum / Float(samples.count)).squareRoot()
    }

    /// ClaudeRequestBuilder.effort and parseResponse.
    static func effortName(code: Int) -> String { ["low", "medium", "high"][min(max(code, 0), 2)] }
    static func httpSuccess(status: Int) -> Bool { (200..<300).contains(status) }

    /// RoutingTranslator.
    static func preferredEngine(preferClaude: Bool) -> Int { preferClaude ? engineClaude : engineApple }
    static func rethrowsClaudeError(appleFailed: Bool, hasApple: Bool) -> Bool { !appleFailed && !hasApple }
    static func emptyTranslation(resultEmpty: Bool, inputEmpty: Bool) -> Bool { resultEmpty && !inputEmpty }
    static func forgetsAppleReady(engine: Int, errorCode: Int) -> Bool { engine == engineApple && errorCode == errorAssetsMissing }
    static func hasTimeout(ms: Int) -> Bool { ms > 0 }
    /// Kinds in the order of RoutingTranslator.errorCode's cases: 0 other, 1 timeout, 2 assets missing,
    /// 3 unsupported, 4 cloud request (by HTTP status), 5 key missing, 6 refused, 7 empty, 8 URLError.
    static func errorCode(kind: Int, httpStatus: Int) -> Int {
        switch kind {
        case 1: return errorTimeout
        case 2: return errorAssetsMissing
        case 3: return errorUnsupported
        case 4: return errorCode(httpStatus: httpStatus)
        case 5: return errorRejected
        case 6: return errorRefused
        case 7: return errorEmpty
        case 8: return errorNetwork
        default: return errorOther
        }
    }

    /// AppleTranslator.prepare: installed (0) → ready (0), supported (1) → missing (1), else unavailable (2).
    static func packResult(status: Int) -> Int {
        switch status {
        case 0: return 0
        case 1: return 1
        default: return 2
        }
    }

    /// VoiceRanking.preferredNames.
    static func preferredVoiceNames(language: Int) -> [String] {
        switch language {
        case 2: return ["Samantha", "Evan", "Alex"]
        case 1: return ["Milena", "Yuri", "Katya"]
        default: return ["Luciana", "Felipe", "Fernanda"]
        }
    }

    /// VoiceRanking.rank's sort.
    static func voiceBefore(keyA: Int, keyB: Int, nameA: String, nameB: String, idA: String, idB: String) -> Bool {
        if keyA != keyB { return keyA > keyB }
        if nameA != nameB { return nameA < nameB }
        return idA < idB
    }

    /// SystemSpeechSynth.voice(for:): 0 saved, 1 best installed, 2 the language's default.
    static func voiceSource(hasSaved: Bool, hasBest: Bool) -> Int {
        if hasSaved { return 0 }
        if hasBest { return 1 }
        return 2
    }

    /// SystemSpeechSynth.synthesize.
    static func setsRate(rate: Float?, ratePercent: Int) -> Bool { rate != nil || ratePercent != 100 }
    static func baseRateMilli(rate: Float?) -> Int { rate.map { Int(($0 * 1000).rounded()) } ?? defaultUtteranceRateMilli }
    static func utteranceRate(milli: Int) -> Float { Float(milli) / 1000 }

    // MARK: voice and segment rules moved out of Swift 2026-10-15

    /// AppModel.voiceGender: `stored.isEmpty ? voices.first?.id : stored`.
    static func genderReadsStored(storedEmpty: Bool) -> Bool { !storedEmpty }
    /// `if phraseVoiceStart == nil { phraseVoiceStart = start }`.
    static func phraseVoiceStart(start: Double?, windowStart: Double) -> Double { start ?? windowStart }
    /// `arrivals.last?.at ?? Date()`: 0 the last mark, 1 now.
    static func arrivalFallback(hasMarks: Bool) -> Int { hasMarks ? 0 : 1 }
    /// `if !volatileText.isEmpty { .final }`.
    static func flushesVolatile(hasVolatile: Bool) -> Bool { hasVolatile }
    /// `if buffer.format == format { copy }`.
    static func copiesBuffer(sameFormat: Bool) -> Bool { sameFormat }
    /// `converter.downmix = true` (it only acts when the output has fewer channels).
    static func converterDownmixes(inputChannels: Int, outputChannels: Int) -> Bool { inputChannels > outputChannels }

    // MARK: - Neural voices (Supertonic 3 via sherpa-onnx, since 0.1.21)

    static let supertonicVoices = 10
    static let supertonicDefaultFemaleSid = 2
    static let supertonicDefaultMaleSid = 5
    static let supertonicSteps = 8
    static let supertonicBaseSpeedMilli = 1050
    static let supertonicSpeedMinMilli = 500
    static let supertonicSpeedMaxMilli = 2000
    static let supertonicArchiveBytes = 128_774_318

    static func supertonicSid(identifierUTF8 id: [UInt8]) -> Int {
        let prefix = Array("ai.ponte.supertonic.".utf8)
        guard id.count == 22, Array(id.prefix(20)) == prefix else { return -1 }
        let kind = id[20]
        let num = id[21]
        guard (49...53).contains(num) else { return -1 }
        let idx = Int(num - 49)
        if kind == 70 { return idx }
        if kind == 77 { return 5 + idx }
        return -1
    }

    static func isNeuralVoice(identifierUTF8 id: [UInt8]) -> Bool {
        supertonicSid(identifierUTF8: id) >= 0
    }

    static func neuralGender(sid: Int) -> Int {
        if (0...4).contains(sid) { return 2 }
        if (5...9).contains(sid) { return 1 }
        return 0
    }

    static func supertonicPreferredIndex(sid: Int) -> Int {
        guard (0..<supertonicVoices).contains(sid) else { return -1 }
        switch sid {
        case 2: return 0
        case 5: return 1
        case 0: return 2
        case 7: return 3
        default: return 4 + sid
        }
    }

    static func supertonicThreads(perfCores: Int) -> Int {
        if perfCores <= 0 { return 4 }
        return min(4, perfCores)
    }

    static func supertonicSpeedMilli(ratePercent: Int, baseRateMilli: Int) -> Int {
        guard ratePercent > 0, baseRateMilli > 0 else { return supertonicSpeedMinMilli }
        let rp = min(ratePercent, 100_000)
        let br = min(baseRateMilli, 100_000)
        let s = supertonicBaseSpeedMilli * rp * br / (100 * defaultUtteranceRateMilli)
        return min(supertonicSpeedMaxMilli, max(supertonicSpeedMinMilli, s))
    }

    static func useNeuralVoice(neuralReady: Bool, savedEmpty: Bool, savedIsNeural: Bool) -> Bool {
        neuralReady && (savedEmpty || savedIsNeural)
    }

    static func supertonicArchiveOK(bytes: Int) -> Bool {
        bytes == supertonicArchiveBytes
    }
}
